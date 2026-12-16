# tests/integration/test_dunning.py
"""
Chasing an unpaid invoice: what goes out, when, and what never does.

The rules here are the ones that make the difference between a reminder and a
nuisance, so each one is a test rather than a comment:

- one invoice per message, and only the newest step that has come due;
- nothing for money already in or a cancelled invoice;
- a marketing unsubscribe does not stop a bill, and the ladder still cannot be
  used to send anything promotional;
- a step goes out once, even if the sweep runs twice;
- a due date that moves starts the cadence again;
- the last step raises a task for a person, once.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app.models.crm import Contact
from app.models.dunning import InvoiceReminder
from app.models.finance import Invoice, Payment
from app.models.tenant import Tenant
from app.services import dunning
from app.services.consent_service import ConsentService

pytestmark = pytest.mark.asyncio


def _workspace(db: Session, make_workspace_user):
    me = make_workspace_user(role="admin")
    tenant = db.get(Tenant, me.tenant_id)
    tenant.dunning_enabled = True
    db.commit()
    return me, tenant


def _contact(db: Session, me, email="buyer@example.com"):
    contact = Contact(
        tenant_id=me.tenant_id, name="Buyer", email=email, owner_id=me.id
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


def _invoice(db: Session, me, contact, *, due_days_ago: int, total="1000.00", status="issued"):
    invoice = Invoice(
        tenant_id=me.tenant_id,
        contact_id=contact.id,
        total_amount=Decimal(total),
        currency="INR",
        status=status,
        invoice_number="INV/26/0001",
        due_date=datetime.now(timezone.utc) - timedelta(days=due_days_ago),
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice


def _sent():
    """A sender that records what it was given instead of emailing anybody."""
    calls = []

    def send(db, tenant_id, item):
        calls.append(item)

    return calls, send


async def test_one_invoice_one_message_and_only_the_newest_step(db_session, make_workspace_user):
    me, _tenant = _workspace(db_session, make_workspace_user)
    contact = _contact(db_session, me)
    # Twenty days late: the day-14 step is the newest that has arrived, and the
    # day-1 and day-7 steps must not follow it.
    invoice = _invoice(db_session, me, contact, due_days_ago=20)
    calls, send = _sent()

    outcomes = dunning.run(db_session, me.tenant_id, send=send)

    assert [call.step for call in calls] == [3], "one message, and it is the newest step"
    assert calls[0].invoice.id == invoice.id
    assert calls[0].outstanding == Decimal("1000.00")
    assert [o.status for o in outcomes] == ["sent"]
    # The steps the cadence passed are on the record as skipped, with the reason.
    skipped = (
        db_session.query(InvoiceReminder)
        .filter(InvoiceReminder.invoice_id == invoice.id, InvoiceReminder.status == "skipped")
        .all()
    )
    assert {row.step for row in skipped} == {0, 1, 2}


async def test_a_reminder_goes_out_once_even_if_the_sweep_runs_twice(
    db_session, make_workspace_user
):
    me, _tenant = _workspace(db_session, make_workspace_user)
    contact = _contact(db_session, me)
    _invoice(db_session, me, contact, due_days_ago=2)
    calls, send = _sent()

    dunning.run(db_session, me.tenant_id, send=send)
    dunning.run(db_session, me.tenant_id, send=send)

    assert len(calls) == 1, "a second sweep sent the same reminder again"


async def test_money_already_in_is_not_chased(db_session, make_workspace_user):
    me, _tenant = _workspace(db_session, make_workspace_user)
    contact = _contact(db_session, me)
    invoice = _invoice(db_session, me, contact, due_days_ago=9)
    db_session.add(
        Payment(
            tenant_id=me.tenant_id,
            invoice_id=invoice.id,
            amount=Decimal("1000.00"),
            payment_date=datetime.now(timezone.utc),
        )
    )
    db_session.commit()
    calls, send = _sent()

    dunning.run(db_session, me.tenant_id, send=send)

    assert calls == [], "a paid invoice was chased"


async def test_a_cancelled_invoice_is_not_chased(db_session, make_workspace_user):
    me, _tenant = _workspace(db_session, make_workspace_user)
    contact = _contact(db_session, me)
    invoice = _invoice(db_session, me, contact, due_days_ago=9)
    invoice.cancelled_at = datetime.now(timezone.utc)
    db_session.commit()
    calls, send = _sent()

    dunning.run(db_session, me.tenant_id, send=send)

    assert calls == []


async def test_a_marketing_unsubscribe_does_not_stop_a_billing_reminder(
    db_session, make_workspace_user
):
    """
    This test used to assert the opposite, and the opposite was wrong.

    A bill is transactional. The products this is compared against keep billing
    mail out of the marketing opt-out, and a customer who asked for no newsletters
    has not asked to be let off paying. The way out of the ladder is stopping the
    chase on that one invoice by hand, which is audited.

    Kept rather than deleted, so the new rule is pinned by the same test that
    pinned the old one.
    """
    me, _tenant = _workspace(db_session, make_workspace_user)
    contact = _contact(db_session, me)
    _invoice(db_session, me, contact, due_days_ago=9)
    ConsentService(db_session).record(
        me.tenant_id, contact.id, "email", "marketing", "revoked", note="unsubscribe link"
    )
    calls, send = _sent()

    dunning.run(db_session, me.tenant_id, send=send)

    assert len(calls) == 1, "an unpaid bill was not chased because of a marketing opt-out"
    assert calls[0].to_email == contact.email


async def test_a_marketing_unsubscribe_still_stops_every_campaign_path(
    db_session, make_workspace_user
):
    """
    The other half of the rule above: the opt-out is still an opt-out for
    marketing. Campaigns ask this question through ConsentService, on both
    channels, so it is asked here the same way they ask it.
    """
    me, _tenant = _workspace(db_session, make_workspace_user)
    contact = _contact(db_session, me)
    ConsentService(db_session).record(
        me.tenant_id, contact.id, "email", "marketing", "revoked", note="unsubscribe link"
    )

    service = ConsentService(db_session)
    assert service.allows(me.tenant_id, contact.id, "email", "marketing") is False
    assert service.allows(me.tenant_id, contact.id, "whatsapp", "marketing") is False
    # The revocation writes marketing events and nothing else: there is no
    # consent record for a transactional purpose either way, because the billing
    # path does not ask consent at all. It asks whether the bill is still owed.
    assert service.status(me.tenant_id, contact.id, "email", "service") == "none"


async def test_the_ladder_can_only_send_the_bill(db_session, make_workspace_user, monkeypatch):
    """
    The reason a billing email is allowed past a marketing opt-out is that it
    cannot carry anything else. So: the sender always uses the reminder template,
    and the words are the ones this module computes - no caller supplies a body,
    a subject or a template name.
    """
    from app.services import invoice_reminder_email
    from app.services.email_service import Emailer

    me, _tenant = _workspace(db_session, make_workspace_user)
    contact = _contact(db_session, me)
    _invoice(db_session, me, contact, due_days_ago=9)

    sent = {}

    def fake_send(self, **kwargs):
        sent.update(kwargs)

    monkeypatch.setattr(Emailer, "send_mail", fake_send)
    monkeypatch.setattr(invoice_reminder_email, "render_pdf", lambda document: b"%PDF-1.4\n%%EOF\n")

    dunning.run(db_session, me.tenant_id)

    assert sent["template_name"] == "invoice_reminder"
    assert sent["to_email"] == contact.email
    # The subject is the billing sentence for this step, not anything a caller
    # passed in.
    assert sent["subject"].startswith("Invoice INV/26/0001")


async def test_the_last_step_raises_a_task_naming_the_invoice(
    db_session, make_workspace_user
):
    from app.models.task import Task

    me, _tenant = _workspace(db_session, make_workspace_user)
    contact = _contact(db_session, me)
    invoice = _invoice(db_session, me, contact, due_days_ago=31, total="12500.00")
    calls, send = _sent()

    dunning.run(db_session, me.tenant_id, send=send)

    assert [item.step for item in calls] == [dunning.LAST_STEP]
    tasks = db_session.query(Task).filter(Task.tenant_id == me.tenant_id).all()
    assert len(tasks) == 1, "the fifth email was the last thing that happened"
    task = tasks[0]
    assert invoice.invoice_number in task.title
    assert contact.name in task.title
    assert "12,500.00" in task.title
    assert task.owner_id == me.id
    assert task.contact_id == contact.id
    assert task.status == "open"
    assert task.due_at is not None


async def test_the_task_is_raised_once_even_if_the_sweep_runs_twice(
    db_session, make_workspace_user
):
    from app.models.task import Task

    me, _tenant = _workspace(db_session, make_workspace_user)
    contact = _contact(db_session, me)
    _invoice(db_session, me, contact, due_days_ago=31)
    calls, send = _sent()

    dunning.run(db_session, me.tenant_id, send=send)
    dunning.run(db_session, me.tenant_id, send=send)

    assert len(calls) == 1
    assert db_session.query(Task).filter(Task.tenant_id == me.tenant_id).count() == 1


async def test_a_failed_last_send_still_raises_the_task(db_session, make_workspace_user):
    """
    The email failing is exactly when a person has to pick it up, so the task is
    raised on the attempt, not only on a successful send.
    """
    from app.models.task import Task

    me, _tenant = _workspace(db_session, make_workspace_user)
    contact = _contact(db_session, me)
    _invoice(db_session, me, contact, due_days_ago=31)

    def boom(db, tenant_id, item):
        raise RuntimeError("mailbox refused")

    dunning.run(db_session, me.tenant_id, send=boom)

    assert db_session.query(Task).filter(Task.tenant_id == me.tenant_id).count() == 1


async def test_no_email_no_reminder(db_session, make_workspace_user):
    me, _tenant = _workspace(db_session, make_workspace_user)
    contact = _contact(db_session, me, email="")
    _invoice(db_session, me, contact, due_days_ago=9)
    calls, send = _sent()

    dunning.run(db_session, me.tenant_id, send=send)

    assert calls == []


async def test_a_moved_due_date_starts_the_cadence_again(db_session, make_workspace_user):
    me, _tenant = _workspace(db_session, make_workspace_user)
    contact = _contact(db_session, me)
    invoice = _invoice(db_session, me, contact, due_days_ago=2)
    calls, send = _sent()
    dunning.run(db_session, me.tenant_id, send=send)
    assert len(calls) == 1

    # The customer asked for two more weeks and got them.
    invoice.due_date = datetime.now(timezone.utc) - timedelta(days=1)
    db_session.commit()

    dunning.run(db_session, me.tenant_id, send=send)

    assert len(calls) == 2, "the new due date was not treated as a new cadence"
    assert calls[1].due_on == invoice.due_date.date()


async def test_a_failed_send_is_recorded_and_not_retried_forever(
    db_session, make_workspace_user
):
    me, _tenant = _workspace(db_session, make_workspace_user)
    contact = _contact(db_session, me)
    invoice = _invoice(db_session, me, contact, due_days_ago=2)

    def broken(db, tenant_id, item):
        raise RuntimeError("Resend could not be reached")

    outcomes = dunning.run(db_session, me.tenant_id, send=broken)

    assert [o.status for o in outcomes] == ["failed"]
    rows = (
        db_session.query(InvoiceReminder)
        .filter(InvoiceReminder.invoice_id == invoice.id, InvoiceReminder.status == "failed")
        .all()
    )
    assert len(rows) == 1
    assert "Resend" in (rows[0].reason or "")

    # The failure occupies the step, so the next sweep does not try the same
    # address again. A workspace sees the failed row and decides; the software
    # does not hammer a mailbox that is refusing it.
    dunning.run(db_session, me.tenant_id, send=broken)
    still = (
        db_session.query(InvoiceReminder)
        .filter(InvoiceReminder.invoice_id == invoice.id, InvoiceReminder.status == "failed")
        .count()
    )
    assert still == 1


async def test_a_workspace_that_has_not_switched_it_on_sends_nothing(
    db_session, make_workspace_user
):
    me = make_workspace_user(role="admin")
    tenant = db_session.get(Tenant, me.tenant_id)
    tenant.dunning_enabled = False
    db_session.commit()
    contact = _contact(db_session, me)
    _invoice(db_session, me, contact, due_days_ago=9)

    assert me.tenant_id not in dunning.workspaces_with_dunning(db_session)


async def test_a_workspace_that_never_touched_the_setting_is_off(db_session, make_workspace_user):
    """
    The column's default is the safety.

    Every workspace that existed before this feature shipped gets `false` from the
    migration, and a workspace created after it gets `false` from the same server
    default. This asserts the second half against a row nobody has touched, so a
    later change to the model cannot quietly make new workspaces opt in.
    """
    me = make_workspace_user(role="admin")
    tenant = db_session.get(Tenant, me.tenant_id)
    db_session.refresh(tenant)

    assert tenant.dunning_enabled is False
    contact = _contact(db_session, me)
    _invoice(db_session, me, contact, due_days_ago=40)
    assert me.tenant_id not in dunning.workspaces_with_dunning(db_session)
    calls, send = _sent()
    assert dunning.run(db_session, me.tenant_id, send=send) == []
    assert calls == []


async def test_stopping_the_chase_on_one_invoice_is_honoured(
    client, db_session, make_workspace_user, headers_for
):
    """A person can take one invoice out of the cadence without turning it all off."""
    me, _tenant = _workspace(db_session, make_workspace_user)
    contact = _contact(db_session, me)
    invoice = _invoice(db_session, me, contact, due_days_ago=9)

    before = await client.get("/v1/api/finance/dunning", headers=headers_for(me))
    assert before.status_code == 200, before.text
    planned = before.json()["planned"]
    # Membership, not equality: other fixtures in the same run may leave invoices
    # in this workspace, and a test that assumes an empty workspace passes alone
    # and fails in the suite.
    assert invoice.id in [row["invoice_id"] for row in planned]
    # The preview has to be the email, not a summary of it: a formatted amount,
    # the invoice number once, and the words the sender will use.
    assert planned[0]["subject"] == "Invoice INV/26/0001 is still unpaid"
    assert "₹1,000.00" in planned[0]["body"]
    assert planned[0]["body"].count("INV/26/0001") == 1

    stopped = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/chase",
        json={"stopped": True},
        headers=headers_for(me),
    )
    assert stopped.status_code == 200, stopped.text
    assert invoice.id not in [row["invoice_id"] for row in stopped.json()["planned"]]

    calls, send = _sent()
    dunning.run(db_session, me.tenant_id, send=send)
    assert calls == [], "an invoice marked stop-chasing was chased"


async def test_the_switch_is_recorded_and_the_preview_follows_it(
    client, db_session, make_workspace_user, headers_for
):
    """Turning it on is an audited act, and the preview is the sender's own list."""
    from app.models.audit import AuditLog

    me = make_workspace_user(role="admin")
    contact = _contact(db_session, me)
    _invoice(db_session, me, contact, due_days_ago=9)

    off = await client.get("/v1/api/finance/dunning", headers=headers_for(me))
    assert off.json()["enabled"] is False
    assert len(off.json()["planned"]) == 1, "the preview shows what would go out, even when off"

    on = await client.patch(
        "/v1/api/finance/dunning", json={"enabled": True}, headers=headers_for(me)
    )
    assert on.status_code == 200, on.text
    assert on.json()["enabled"] is True

    row = (
        db_session.query(AuditLog)
        .filter(AuditLog.tenant_id == me.tenant_id, AuditLog.action == "dunning_enabled")
        .first()
    )
    assert row is not None, "turning reminders on left no audit entry"
