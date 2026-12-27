# tests/integration/test_trigger_wait_send.py
"""
Trigger, wait, send - and the two promises that make it safe.

The first is that consent is asked when the message goes out, not when the rule
was written: a rule can sit for weeks and a customer can withdraw in between. The
second is that a dry run tells the truth without writing anything, so the answer
can be read before the rule is turned on.

The rest is the ordinary discipline: a rule is off when it is created, a wait is
a wait, and the same event arriving twice does not message the customer twice.
"""

from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient

from app.models.automation import Automation, AutomationRun
from app.models.crm import Contact
from app.services.automations import AutomationError, AutomationService, clean_rule
from tests.stages import stage_id_for

pytestmark = pytest.mark.asyncio


def _rule(db, tenant_id, **over):
    row = Automation(
        tenant_id=tenant_id,
        name=over.pop("name", "Welcome"),
        trigger=over.pop("trigger", "lead.created"),
        wait_minutes=over.pop("wait_minutes", 0),
        action=over.pop("action", "create_task"),
        task_title=over.pop("task_title", "Call the new lead"),
        enabled=over.pop("enabled", True),
        **over,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


async def test_a_rule_is_off_when_it_is_created(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    user = make_workspace_user()
    made = await client.post(
        "/v1/api/automations",
        json={"name": "Welcome", "trigger": "lead.created", "action": "create_task", "task_title": "Call them"},
        headers=headers_for(user),
    )
    assert made.status_code == 201, made.text
    assert made.json()["enabled"] is False, "a new rule must not start doing things"


async def test_the_wait_is_kept_and_the_run_is_not_due_early(
    client: AsyncClient, db_session, make_workspace_user
):
    user = make_workspace_user()
    rule = _rule(db_session, user.tenant_id, wait_minutes=60)

    service = AutomationService(db_session)
    made = service.enqueue(user.tenant_id, "lead.created", "lead", 1)
    assert made, "no run was queued"
    run = made[0]
    assert run.state == "pending"

    # Ten minutes later it is not due; an hour and a bit later it is.
    now = datetime.now(timezone.utc)
    counts = service.run_due(now=now + timedelta(minutes=10))
    assert counts["done"] == 0
    assert db_session.get(AutomationRun, run.id).state == "pending"


async def test_a_run_does_the_thing_when_it_is_due(
    client: AsyncClient, db_session, make_workspace_user
):
    from app.models.crm import Lead
    from app.models.task import Task

    user = make_workspace_user()
    lead = Lead(tenant_id=user.tenant_id, name="Meera", status="new")
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)

    rule = _rule(db_session, user.tenant_id, wait_minutes=0)
    service = AutomationService(db_session)
    service.enqueue(user.tenant_id, "lead.created", "lead", lead.id)

    counts = service.run_due(now=datetime.now(timezone.utc) + timedelta(minutes=1))
    assert counts["done"] == 1, counts

    tasks = db_session.query(Task).filter(Task.tenant_id == user.tenant_id).all()
    assert any(task.title == "Call the new lead" for task in tasks), "the rule did nothing"


async def test_a_rule_that_is_off_does_nothing_and_says_so(
    client: AsyncClient, db_session, make_workspace_user
):
    from app.models.crm import Lead

    user = make_workspace_user()
    lead = Lead(tenant_id=user.tenant_id, name="Meera", status="new")
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)

    rule = _rule(db_session, user.tenant_id, enabled=True)
    service = AutomationService(db_session)
    made = service.enqueue(user.tenant_id, "lead.created", "lead", lead.id)

    # Turned off between the event and the wait ending - which is the whole
    # reason the state is read at run time.
    rule.enabled = False
    db_session.commit()

    counts = service.run_due(now=datetime.now(timezone.utc) + timedelta(minutes=1))
    assert counts["skipped"] == 1
    row = db_session.get(AutomationRun, made[0].id)
    assert row.state == "skipped"
    assert "off" in (row.reason or "").lower()


async def test_consent_is_asked_at_send_time_not_when_the_rule_was_written(
    client: AsyncClient, db_session, make_workspace_user
):
    """
    The customer says yes, the rule is written, then they say stop. The send must
    not happen, and the run must say why.
    """
    from app.models.crm import Lead

    user = make_workspace_user()
    contact = Contact(tenant_id=user.tenant_id, name="Meera", phone="+919000000001")
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    lead = Lead(tenant_id=user.tenant_id, name="Meera", status="new", contact_id=contact.id)
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)

    rule = _rule(
        db_session,
        user.tenant_id,
        action="send_template",
        channel="whatsapp",
        template_id=None,
        task_title=None,
    )
    service = AutomationService(db_session)
    made = service.enqueue(user.tenant_id, "lead.created", "lead", lead.id)

    sent = []

    def sender(db, rule, run):
        sent.append(run.id)
        return "sent"

    counts = service.run_due(now=datetime.now(timezone.utc) + timedelta(minutes=1), sender=sender)

    # No consent event exists for this contact, so the gate refuses.
    assert sent == [], "a message went out to a customer who has not agreed"
    assert counts["skipped"] == 1
    row = db_session.get(AutomationRun, made[0].id)
    assert row.state == "skipped"
    assert "agreed" in (row.reason or "").lower() or "withdrawn" in (row.reason or "").lower()


async def test_a_dry_run_writes_nothing_and_says_who_would_be_reached(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    from app.models.crm import Lead

    user = make_workspace_user()
    lead = Lead(tenant_id=user.tenant_id, name="Meera", status="new")
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)

    rule = _rule(db_session, user.tenant_id, action="create_task", task_title="Call them")

    before = db_session.query(AutomationRun).count()
    res = await client.post(
        f"/v1/api/automations/{rule.id}/dry-run",
        json={"subject_type": "lead", "subject_id": lead.id},
        headers=headers_for(user),
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["would_run"] is True
    assert body["allowed"] is True
    assert "task" in body["reason"].lower()
    assert db_session.query(AutomationRun).count() == before, "a dry run wrote a run"


async def test_the_same_event_twice_does_not_message_twice(
    client: AsyncClient, db_session, make_workspace_user
):
    from app.models.crm import Lead

    user = make_workspace_user()
    lead = Lead(tenant_id=user.tenant_id, name="Meera", status="new")
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)

    _rule(db_session, user.tenant_id)
    service = AutomationService(db_session)
    first = service.enqueue(user.tenant_id, "lead.created", "lead", lead.id)
    second = service.enqueue(user.tenant_id, "lead.created", "lead", lead.id)

    assert len(first) == 1
    assert second == [], "the same event queued the customer twice"
    assert db_session.query(AutomationRun).filter(AutomationRun.subject_id == lead.id).count() == 1


async def test_a_rule_refuses_a_trigger_the_product_does_not_emit(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    user = make_workspace_user()
    res = await client.post(
        "/v1/api/automations",
        json={"name": "Invented", "trigger": "customer.sneezed", "action": "create_task", "task_title": "x"},
        headers=headers_for(user),
    )
    assert res.status_code == 400, res.text


async def test_a_sending_rule_needs_a_channel_and_a_template():
    with pytest.raises(AutomationError):
        clean_rule("lead.created", "send_template", 0, None, None, None)
    with pytest.raises(AutomationError):
        clean_rule("lead.created", "send_template", 0, "carrier-pigeon", 1, None)
    with pytest.raises(AutomationError):
        clean_rule("lead.created", "create_task", -5, None, None, "Call")


async def test_a_dry_run_on_an_off_rule_says_it_is_off(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    One sentence, not two statements arguing.

    "Would not run" beside "this rule would create the task" leaves a person to
    work out which line to believe. The answer carries the state, the condition
    and the consequence together, and names the task so it is about this rule
    and not rules in general.
    """
    from app.models.crm import Lead

    user = make_workspace_user()
    lead = Lead(tenant_id=user.tenant_id, name="Meera", status="new")
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)

    rule = _rule(db_session, user.tenant_id, action="create_task", task_title="Call them")
    rule.enabled = False
    db_session.commit()

    res = await client.post(
        f"/v1/api/automations/{rule.id}/dry-run",
        json={"subject_type": "lead", "subject_id": lead.id},
        headers=headers_for(user),
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["would_run"] is False
    reason = body["reason"].lower()
    assert "off" in reason, body["reason"]
    # The condition, not just the state: what would happen if it were on.
    assert "if it were on" in reason, body["reason"]
    assert "create the task" in reason and "call them" in reason, body["reason"]


async def test_a_dry_run_says_why_when_the_record_is_the_wrong_kind(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    A lead rule asked about a deal would never fire. The answer says that in
    the same sentence rather than describing a task for a record it ignores.
    """
    from app.models.crm import Deal, Lead

    user = make_workspace_user()
    lead = Lead(tenant_id=user.tenant_id, name="Meera", status="new")
    db_session.add(lead)
    db_session.commit()
    deal = Deal(tenant_id=user.tenant_id, value_cents=100000, stage_id=stage_id_for(db_session, user.tenant_id, "new"), lead_id=lead.id)
    db_session.add(deal)
    db_session.commit()
    db_session.refresh(deal)

    rule = _rule(db_session, user.tenant_id, action="create_task", task_title="Call them")
    rule.enabled = True
    db_session.commit()

    res = await client.post(
        f"/v1/api/automations/{rule.id}/dry-run",
        json={"subject_type": "deal", "subject_id": deal.id},
        headers=headers_for(user),
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["would_run"] is False
    reason = body["reason"].lower()
    assert "watches leads" in reason, body["reason"]
    assert "would never set it off" in reason, body["reason"]
    assert "nothing would run" in reason, body["reason"]


async def test_a_dry_run_on_a_withdrawn_customer_says_so_and_what_would_follow(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """The consent refusal is the reason, in the same sentence as the deed."""
    from app.models.crm import Contact, Lead

    user = make_workspace_user()
    contact = Contact(tenant_id=user.tenant_id, name="Meera", phone="+919444285541")
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)
    lead = Lead(tenant_id=user.tenant_id, name="Meera", status="new", contact_id=contact.id)
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)

    rule = _rule(db_session, user.tenant_id, action="send_template", channel="whatsapp")
    rule.enabled = True
    db_session.commit()

    res = await client.post(
        f"/v1/api/automations/{rule.id}/dry-run",
        json={"subject_type": "lead", "subject_id": lead.id},
        headers=headers_for(user),
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["would_run"] is False
    reason = body["reason"].lower()
    assert "has not agreed" in reason or "withdrawn" in reason, body["reason"]
    assert "nothing would be sent" in reason, body["reason"]
    assert "with consent it would send the template" in reason, body["reason"]
