# tests/integration/test_contact_delete_keeps_the_work.py
"""
Deleting a customer does not delete the work or the evidence.

Two foreign keys to contacts used to cascade, so removing a customer took their
tasks and their consent history with them:

- a task about a customer is work somebody still has to do, and it does not stop
  mattering because the customer record was removed;
- a consent event is the evidence that we were allowed to message somebody, and
  the model's own docstring says the app never deletes them. The database was
  deleting them behind the app's back.

What this pins: the task and the consent events survive with their contact
unlinked, the quote survives unlinked, and a customer with a live invoice
schedule is refused rather than having the billing stopped quietly.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.consent import ConsentEvent
from app.models.crm import Contact
from app.models.quote import Quote
from app.models.recurring import InvoiceSchedule
from app.models.task import Task

pytestmark = pytest.mark.asyncio


def _customer(db: Session, tenant_id: int, owner_id: int) -> Contact:
    contact = Contact(
        tenant_id=tenant_id,
        name="Customer To Remove",
        phone=f"+1555{uuid.uuid4().int % 10**7:07d}",
        owner_id=owner_id,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


async def test_removing_a_customer_keeps_the_task_the_quote_and_the_consent(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    contact = _customer(db_session, test_user.tenant_id, test_user.id)

    task = Task(
        tenant_id=test_user.tenant_id,
        title="Call about the delivery",
        owner_id=test_user.id,
        contact_id=contact.id,
    )
    quote = Quote(
        tenant_id=test_user.tenant_id,
        contact_id=contact.id,
        number=f"Q/T/{uuid.uuid4().hex[:6]}",
        status="draft",
        subtotal=Decimal("100.00"),
        total_amount=Decimal("100.00"),
    )
    consent = ConsentEvent(
        tenant_id=test_user.tenant_id,
        contact_id=contact.id,
        channel="whatsapp",
        purpose="service",
        action="granted",
    )
    db_session.add_all([task, quote, consent])
    db_session.commit()
    for row in (task, quote, consent):
        db_session.refresh(row)

    response = await client.delete(
        f"/v1/api/contacts/{contact.id}",
        headers={**auth_headers, "X-Confirm-Password": "SecurePass123!"},
    )
    assert response.status_code in (200, 204), response.text

    db_session.expire_all()
    assert db_session.get(Contact, contact.id) is None

    surviving_task = db_session.get(Task, task.id)
    assert surviving_task is not None, "deleting a customer deleted their task"
    assert surviving_task.contact_id is None
    assert surviving_task.title == "Call about the delivery"

    surviving_quote = db_session.get(Quote, quote.id)
    assert surviving_quote is not None
    assert surviving_quote.contact_id is None

    surviving_consent = db_session.get(ConsentEvent, consent.id)
    assert surviving_consent is not None, "deleting a customer deleted the consent history"
    assert surviving_consent.contact_id is None
    assert surviving_consent.action == "granted"


async def test_a_customer_with_a_live_invoice_schedule_is_refused(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """A standing instruction to bill them is a decision, not a cascade."""
    contact = _customer(db_session, test_user.tenant_id, test_user.id)
    db_session.add(
        InvoiceSchedule(
            tenant_id=test_user.tenant_id,
            name="Monthly retainer",
            contact_id=contact.id,
            frequency="monthly",
            interval_count=1,
            start_on=date.today(),
            next_run_on=date.today(),
            status="active",
        )
    )
    db_session.commit()

    response = await client.delete(
        f"/v1/api/contacts/{contact.id}",
        headers={**auth_headers, "X-Confirm-Password": "SecurePass123!"},
    )

    assert response.status_code == 409, response.text
    assert "schedule" in response.text.lower()

    db_session.expire_all()
    assert db_session.get(Contact, contact.id) is not None, "a refused delete removed the customer anyway"
