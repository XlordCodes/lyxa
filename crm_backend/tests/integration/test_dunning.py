# tests/integration/test_dunning.py
"""
Chasing an unpaid invoice: what goes out, when, and what never does.

The rules here are the ones that make the difference between a reminder and a
nuisance, so each one is a test rather than a comment:

- one invoice per message, and only the newest step that has come due;
- nothing for money already in, a cancelled invoice, or a customer who asked not
  to be emailed;
- a step goes out once, even if the sweep runs twice;
- a due date that moves starts the cadence again.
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


def _invoice(db: Session, me, contact, *, due_days_ago: int, total="1000.00", status="sent"):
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


async def test_a_customer_who_unsubscribed_is_not_chased(db_session, make_workspace_user):
    me, _tenant = _workspace(db_session, make_workspace_user)
    contact = _contact(db_session, me)
    _invoice(db_session, me, contact, due_days_ago=9)
    ConsentService(db_session).record(
        me.tenant_id, contact.id, "email", "marketing", "revoked", note="unsubscribe link"
    )
    calls, send = _sent()

    dunning.run(db_session, me.tenant_id, send=send)

    assert calls == [], "somebody who asked not to be emailed was emailed"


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

    assert dunning.workspaces_with_dunning(db_session) == []
