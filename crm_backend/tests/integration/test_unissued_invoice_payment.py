# tests/integration/test_unissued_invoice_payment.py
"""
Money against a document that was never issued.

A draft invoice has no serial and no tax document: it is a form somebody is
still filling in, not a bill. Recording a payment against one used to work, and
the status writer then flipped the draft straight to ``partial`` - which put a
never-issued invoice on the receivables board, in the dunning queue and in the
month's invoiced total, with a serial no customer ever saw.

The refusal is the rule. These tests are the class: every payment path that
takes an invoice id must refuse a draft, and a refused payment must leave no
trace of itself behind.
"""

import uuid

import pytest
from decimal import Decimal
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.crm import Contact
from app.models.finance import Invoice, LedgerEntry, Payment

from tests.integration.money_fixtures import issue_invoice_for_payment

pytestmark = pytest.mark.asyncio


def _draft_invoice(db: Session, tenant_id: int, owner_id: int) -> Invoice:
    contact = Contact(
        tenant_id=tenant_id,
        name=f"Draft Co {uuid.uuid4().hex[:6]}",
        phone=f"+1555{uuid.uuid4().int % 10**7:07d}",
        owner_id=owner_id,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)

    invoice = Invoice(
        tenant_id=tenant_id,
        contact_id=contact.id,
        total_amount=Decimal("100.00"),
        status="draft",
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice


async def test_a_payment_against_a_draft_is_refused_and_leaves_nothing_behind(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    invoice = _draft_invoice(db_session, test_user.tenant_id, test_user.id)

    response = await client.post(
        "/v1/api/finance/payments",
        json={"invoice_id": invoice.id, "amount": "100.00", "method": "cash"},
        headers=auth_headers,
    )

    assert response.status_code == 400, response.text
    assert "draft" in response.text.lower()

    db_session.expire_all()
    assert db_session.query(Payment).filter(Payment.invoice_id == invoice.id).count() == 0
    assert (
        db_session.query(LedgerEntry)
        .filter(
            LedgerEntry.tenant_id == test_user.tenant_id,
            LedgerEntry.reference_entity == "Payment",
        )
        .count()
        == 0
    )
    assert db_session.get(Invoice, invoice.id).status == "draft"


async def test_an_issued_invoice_still_takes_a_payment(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """The refusal is about the document's state, not about refusing payments."""
    contact = _draft_invoice(db_session, test_user.tenant_id, test_user.id)
    invoice_id = await issue_invoice_for_payment(
        client, auth_headers, db_session, test_user.tenant_id, contact.contact_id, "100.00"
    )

    response = await client.post(
        "/v1/api/finance/payments",
        json={"invoice_id": invoice_id, "amount": "100.00", "method": "cash"},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "paid"
