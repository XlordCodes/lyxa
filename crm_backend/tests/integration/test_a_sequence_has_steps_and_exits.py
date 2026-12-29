# tests/integration/test_a_sequence_has_steps_and_exits.py
"""
A drip: more than one message, with waits between them and a way to stop.

The product had one step. An automation fires once per record - wait, then do one
thing - and nothing cancels it, so "follow up three times unless they answer"
could not be written down. The queue's line for this item was "automations can
send; there is no drip with stops and exits".

The exits are what this is really about. A sequence that keeps sending after a
customer replied is worse than no sequence: it tells them nobody is reading. So
each test below is a way a sequence should end, or a reason it should not start.

No provider is anywhere near these tests: the sender is injected, the way the
automation tests inject one, and it records what it would have sent.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app.models.automation import SequenceRun
from app.models.chat import ChatMessage
from app.models.crm import Contact
from app.services.sequences import SequenceService

pytestmark = pytest.mark.asyncio


def _contact(db, user) -> Contact:
    contact = Contact(
        tenant_id=user.tenant_id,
        name="Sequence Co",
        phone=f"+1555{uuid.uuid4().int % 10**7:07d}",
        owner_id=user.id,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


async def _sequence(client, headers, name="Follow up", steps=None):
    created = await client.post(
        "/v1/api/sequences", json={"name": name, "trigger": "lead.created"}, headers=headers
    )
    assert created.status_code == 201, created.text
    sequence_id = created.json()["id"]

    steps = steps or [
        {"wait_minutes": 0, "action": "create_task", "task_title": "Call them"},
        {"wait_minutes": 60, "action": "create_task", "task_title": "Call them again"},
    ]
    configured = await client.put(
        f"/v1/api/sequences/{sequence_id}/steps", json={"steps": steps}, headers=headers
    )
    assert configured.status_code == 200, configured.text
    assert [s["position"] for s in configured.json()["steps"]] == list(range(1, len(steps) + 1))
    return sequence_id


def _template(db, user):
    """A real template row: a step that sends names one, and the column is a foreign key."""
    from app.models.whatsapp_template import WhatsAppTemplate

    template = WhatsAppTemplate(
        tenant_id=user.tenant_id,
        name=f"seq_{uuid.uuid4().hex[:6]}",
        language="en_US",
        category="UTILITY",
        status="APPROVED",
        components=[{"type": "BODY", "text": "Hello"}],
        created_by=user.id,
    )
    db.add(template)
    db.commit()
    db.refresh(template)
    return template


async def _lead(client, headers, contact_id):
    created = await client.post(
        "/v1/api/leads/",
        json={"name": f"Seq {uuid.uuid4().hex[:6]}", "contact_id": contact_id},
        headers=headers,
    )
    assert created.status_code in (200, 201), created.text
    return created.json()["id"]


def _start(db, user, sequence_id, lead_id, now=None):
    service = SequenceService(db)
    sequence = service.get(user.tenant_id, sequence_id)
    return service.start(
        user.tenant_id, sequence, subject_type="lead", subject_id=lead_id, now=now
    )


def _sent_recorder():
    sent = []

    def sender(db, sequence, step, run):
        sent.append((step.position, run.subject_id))
        return f"Sent step {step.position}."

    return sent, sender


async def test_a_two_step_sequence_sends_both_with_the_wait_between(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    contact = _contact(db_session, me)
    headers = headers_for(me)
    lead_id = await _lead(client, headers, contact.id)
    template = _template(db_session, me)
    # Consent is asked at send time, every time, so this sequence can only send
    # if the customer has agreed to be emailed.
    from app.services.consent_service import ConsentService

    ConsentService(db_session).record(
        me.tenant_id,
        contact.id,
        "email",
        "marketing",
        "granted",
        basis="explicit",
        source="in_person",
        wording="Yes, email me.",
        actor_id=me.id,
    )
    sequence_id = await _sequence(
        client,
        headers,
        steps=[
            {
                "wait_minutes": 0,
                "action": "send_template",
                "channel": "email",
                "template_id": template.id,
            },
            {
                "wait_minutes": 120,
                "action": "send_template",
                "channel": "email",
                "template_id": template.id,
            },
        ],
    )
    enabled = await client.post(
        f"/v1/api/sequences/{sequence_id}/enabled", json={"enabled": True}, headers=headers
    )
    assert enabled.status_code == 200, enabled.text

    now = datetime.now(timezone.utc)
    _start(db_session, me, sequence_id, lead_id, now=now)

    sent, sender = _sent_recorder()
    service = SequenceService(db_session)
    first = service.run_due(now=now + timedelta(minutes=1), sender=sender)
    assert first["done"] == 1, first
    assert sent == [(1, lead_id)], sent

    # The second step is queued for its own wait, not sent immediately.
    early = service.run_due(now=now + timedelta(minutes=30), sender=sender)
    assert early["done"] == 0, "step two went out before its wait was up"
    later = service.run_due(now=now + timedelta(minutes=125), sender=sender)
    assert later["done"] == 1, later
    assert sent == [(1, lead_id), (2, lead_id)]


async def test_a_reply_stops_the_sequence_and_says_so(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    contact = _contact(db_session, me)
    headers = headers_for(me)
    lead_id = await _lead(client, headers, contact.id)
    sequence_id = await _sequence(client, headers)
    await client.post(
        f"/v1/api/sequences/{sequence_id}/enabled", json={"enabled": True}, headers=headers
    )

    now = datetime.now(timezone.utc)
    _start(db_session, me, sequence_id, lead_id, now=now)
    sent, sender = _sent_recorder()
    service = SequenceService(db_session)
    assert service.run_due(now=now + timedelta(minutes=1), sender=sender)["done"] == 1

    # The customer answers before step two is due.
    db_session.add(
        ChatMessage(
            tenant_id=me.tenant_id,
            from_number=contact.phone,
            text="Got it, thanks",
            message_id=f"wamid.{uuid.uuid4().hex}",
            created_at=now + timedelta(minutes=10),
        )
    )
    db_session.commit()

    stopped = service.run_due(now=now + timedelta(minutes=90), sender=sender)
    assert stopped["stopped"] == 1, stopped
    assert stopped["done"] == 0, "step two went out after the customer replied"

    db_session.expire_all()
    second = (
        db_session.query(SequenceRun)
        .filter(
            SequenceRun.sequence_id == sequence_id,
            SequenceRun.step_position == 2,
        )
        .one()
    )
    assert second.state == "stopped"
    assert "replied" in (second.reason or ""), second.reason


async def test_a_payment_stops_the_sequence(
    client, db_session, make_workspace_user, headers_for
):
    """A customer who has paid should not be chased for a call."""
    from app.models.finance import Invoice, Payment

    me = make_workspace_user()
    contact = _contact(db_session, me)
    headers = headers_for(me)
    lead_id = await _lead(client, headers, contact.id)
    sequence_id = await _sequence(client, headers)
    await client.post(
        f"/v1/api/sequences/{sequence_id}/enabled", json={"enabled": True}, headers=headers
    )

    now = datetime.now(timezone.utc)
    _start(db_session, me, sequence_id, lead_id, now=now)
    sent, sender = _sent_recorder()
    service = SequenceService(db_session)
    assert service.run_due(now=now + timedelta(minutes=1), sender=sender)["done"] == 1

    invoice = Invoice(
        tenant_id=me.tenant_id,
        contact_id=contact.id,
        total_amount=100,
        status="sent",
    )
    db_session.add(invoice)
    db_session.commit()
    db_session.refresh(invoice)
    db_session.add(
        Payment(
            tenant_id=me.tenant_id,
            invoice_id=invoice.id,
            amount=100,
            method="cash",
            payment_date=now + timedelta(minutes=5),
        )
    )
    db_session.commit()

    stopped = service.run_due(now=now + timedelta(minutes=90), sender=sender)
    assert stopped["stopped"] == 1, stopped
    db_session.expire_all()
    second = (
        db_session.query(SequenceRun)
        .filter(SequenceRun.sequence_id == sequence_id, SequenceRun.step_position == 2)
        .one()
    )
    assert "paid" in (second.reason or ""), second.reason


async def test_a_sequence_that_is_off_sends_nothing(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    contact = _contact(db_session, me)
    headers = headers_for(me)
    lead_id = await _lead(client, headers, contact.id)
    sequence_id = await _sequence(client, headers)
    # Deliberately never switched on.
    now = datetime.now(timezone.utc)
    _start(db_session, me, sequence_id, lead_id, now=now)

    sent, sender = _sent_recorder()
    counts = SequenceService(db_session).run_due(now=now + timedelta(minutes=1), sender=sender)
    assert counts["done"] == 0 and counts["stopped"] == 1, counts
    assert sent == [], sent


async def test_a_sequence_with_no_steps_cannot_be_switched_on(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    headers = headers_for(me)
    created = await client.post(
        "/v1/api/sequences", json={"name": "Empty", "trigger": "lead.created"}, headers=headers
    )
    assert created.status_code == 201, created.text
    refused = await client.post(
        f"/v1/api/sequences/{created.json()['id']}/enabled",
        json={"enabled": True},
        headers=headers,
    )
    assert refused.status_code == 400, refused.text
    assert "step" in refused.text.lower()
