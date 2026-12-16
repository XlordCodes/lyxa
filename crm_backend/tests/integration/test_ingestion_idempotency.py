# tests/integration/test_ingestion_idempotency.py
"""
A delivery that is retried must not create a second record or count money twice.

WhatsApp message deliveries were already deduplicated on the provider's message
id (see test_webhook_idempotency.py). Two paths were not:

- recording a payment, where a client that never saw its answer would retry and
  the second call recorded a second payment, a second ledger credit, and an
  invoice that could look overpaid;
- status receipts, which upsert a row and are safe, but nothing said so.

Everything here goes through the HTTP endpoint, not the service, because the
shape that broke was the one a client actually calls.
"""

import hashlib
import hmac
import json
import time
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.chat import ChatMessage, Conversation
from app.models.crm import Contact
from app.models.extensions import MessageStatus
from app.models.finance import Invoice, LedgerEntry, Payment
from app.models.tenant import Tenant
from app.repos.finance_repo import FinanceRepo

from tests.integration.money_fixtures import issue_invoice_for_payment

pytestmark = pytest.mark.asyncio


def _contact(db: Session, tenant_id: int, owner_id: int) -> Contact:
    contact = Contact(
        tenant_id=tenant_id,
        name="Idempotency Co",
        phone=f"+1555{uuid.uuid4().int % 10**7:07d}",
        owner_id=owner_id,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


async def _invoice(
    client: AsyncClient, headers: dict, db: Session, tenant_id: int, contact_id: int, total: str = "100.00"
) -> int:
    """An issued invoice for exactly ``total``: a draft cannot take a payment."""
    return await issue_invoice_for_payment(client, headers, db, tenant_id, contact_id, total)


# =============================================================================
# Payments
# =============================================================================

async def test_a_retried_payment_is_recorded_once(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    invoice_id = await _invoice(client, auth_headers, db_session, test_user.tenant_id, contact.id)

    payload = {
        "invoice_id": invoice_id,
        "amount": "100.00",
        "method": "stripe",
        "reference_id": f"pi_{uuid.uuid4().hex}",
    }

    first = await client.post("/v1/api/finance/payments", json=payload, headers=auth_headers)
    second = await client.post("/v1/api/finance/payments", json=payload, headers=auth_headers)

    assert first.status_code == 200, first.text
    # A retry is answered, not refused. A client that never saw the first
    # answer cannot tell the difference, and stops retrying.
    assert second.status_code == 200, second.text
    assert second.json()["id"] == invoice_id

    payments = db_session.query(Payment).filter(Payment.invoice_id == invoice_id).all()
    assert len(payments) == 1, f"Expected one payment, found {len(payments)}"

    credits = (
        db_session.query(LedgerEntry)
        .filter(
            LedgerEntry.tenant_id == test_user.tenant_id,
            LedgerEntry.reference_entity == "Payment",
        )
        .all()
    )
    assert len(credits) == 1, f"Expected one ledger credit, found {len(credits)}"

    invoice = db_session.get(Invoice, invoice_id)
    db_session.refresh(invoice)
    assert invoice.status == "paid"
    assert sum((p.amount for p in payments), start=0) == invoice.total_amount


async def test_the_index_is_the_guard_when_the_service_check_is_skipped(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session, monkeypatch
):
    """
    The service lookup is the fast path. Two deliveries racing past it both
    reach the insert, and the unique index is what stops the second one - so
    the retry is tested with the lookup disabled.

    The amount is half the invoice on purpose: it passes the overpayment check,
    which a full-payment retry would not, so the second insert actually runs.
    """
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    invoice_id = await _invoice(client, auth_headers, db_session, test_user.tenant_id, contact.id)
    reference = f"pi_{uuid.uuid4().hex}"
    payload = {"invoice_id": invoice_id, "amount": "40.00", "method": "stripe", "reference_id": reference}

    first = await client.post("/v1/api/finance/payments", json=payload, headers=auth_headers)
    assert first.status_code == 200, first.text

    # The check runs before the other delivery has landed, so it misses; the
    # recovery lookup after the collision is the one that finds the winner.
    real_lookup = FinanceRepo.get_payment_by_reference
    calls = {"count": 0}

    def raced_lookup(self, tenant_id, reference_id):
        calls["count"] += 1
        if calls["count"] == 1:
            return None
        return real_lookup(self, tenant_id, reference_id)

    monkeypatch.setattr(FinanceRepo, "get_payment_by_reference", raced_lookup)
    second = await client.post("/v1/api/finance/payments", json=payload, headers=auth_headers)

    assert second.status_code == 200, second.text
    payments = db_session.query(Payment).filter(Payment.invoice_id == invoice_id).all()
    assert len(payments) == 1, f"Expected one payment, found {len(payments)}"


async def test_two_different_references_are_two_payments(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """The dedupe key is the reference, not the invoice or the amount."""
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    invoice_id = await _invoice(client, auth_headers, db_session, test_user.tenant_id, contact.id)

    for amount, reference in (("40.00", f"pi_{uuid.uuid4().hex}"), ("60.00", f"pi_{uuid.uuid4().hex}")):
        response = await client.post(
            "/v1/api/finance/payments",
            json={
                "invoice_id": invoice_id,
                "amount": amount,
                "method": "bank_transfer",
                "reference_id": reference,
            },
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text

    payments = db_session.query(Payment).filter(Payment.invoice_id == invoice_id).all()
    assert len(payments) == 2


async def test_a_payment_without_a_reference_is_never_treated_as_a_duplicate(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """Cash has no provider reference, and two cash payments are two payments."""
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    invoice_id = await _invoice(client, auth_headers, db_session, test_user.tenant_id, contact.id)

    for amount in ("10.00", "20.00"):
        response = await client.post(
            "/v1/api/finance/payments",
            json={"invoice_id": invoice_id, "amount": amount, "method": "cash"},
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text

    payments = db_session.query(Payment).filter(Payment.invoice_id == invoice_id).all()
    assert len(payments) == 2


# =============================================================================
# Status receipts
# =============================================================================

def _signed(payload: dict):
    body = json.dumps(payload).encode("utf-8")
    signature = hmac.new(
        settings.WHATSAPP_APP_SECRET.encode(), body, hashlib.sha256
    ).hexdigest()
    return body, {
        "X-Hub-Signature-256": f"sha256={signature}",
        "Content-Type": "application/json",
    }


def _status_delivery(phone_number_id: str, wamid: str, status: str) -> dict:
    return {
        "object": "whatsapp_business_account",
        "entry": [{
            "id": "123456789",
            "changes": [{
                "field": "messages",
                "value": {
                    "messaging_product": "whatsapp",
                    "metadata": {"phone_number_id": phone_number_id},
                    "statuses": [{
                        "id": wamid,
                        "status": status,
                        "timestamp": str(int(time.time())),
                    }],
                },
            }],
        }],
    }


async def test_a_retried_status_receipt_is_stored_once(
    client: AsyncClient, db_session: Session, make_workspace_user
):
    user = make_workspace_user()
    tenant = db_session.get(Tenant, user.tenant_id)
    phone_number_id = f"PNID{uuid.uuid4().hex[:10]}"
    tenant.wa_phone_number_id = phone_number_id
    db_session.commit()

    wamid = f"wamid.{uuid.uuid4().hex}"
    conversation = Conversation(tenant_id=user.tenant_id, customer_number="+15550001234")
    db_session.add(conversation)
    db_session.commit()
    db_session.refresh(conversation)

    message = ChatMessage(
        tenant_id=user.tenant_id,
        conversation_id=conversation.id,
        from_number="+15550001234",
        text="did my order ship?",
        message_id=wamid,
    )
    db_session.add(message)
    db_session.commit()
    db_session.refresh(message)

    body, headers = _signed(_status_delivery(phone_number_id, wamid, "delivered"))
    first = await client.post("/v1/api/webhooks/whatsapp", content=body, headers=headers)
    second = await client.post("/v1/api/webhooks/whatsapp", content=body, headers=headers)

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text

    rows = db_session.query(MessageStatus).filter(MessageStatus.message_id == message.id).all()
    assert len(rows) == 1, f"Expected one status row, found {len(rows)}"
    assert rows[0].wa_status == "delivered"


async def test_a_late_delivered_receipt_does_not_undo_a_read(
    client: AsyncClient, db_session: Session, make_workspace_user
):
    """
    StatusService guards this and nothing tested it.

    WhatsApp does not guarantee receipt order, so a message can be marked read
    and then receive a "delivered" receipt afterwards. Downgrading the row
    would tell the dashboard the customer never opened a message they did, and
    would move the message back out of the read count. The guard is the
    `wa_status == "read" and new_status == "delivered"` branch in
    app/services/status_service.py.
    """
    user = make_workspace_user()
    tenant = db_session.get(Tenant, user.tenant_id)
    phone_number_id = f"PNID{uuid.uuid4().hex[:10]}"
    tenant.wa_phone_number_id = phone_number_id
    db_session.commit()

    wamid = f"wamid.{uuid.uuid4().hex}"
    conversation = Conversation(tenant_id=user.tenant_id, customer_number="+15550001235")
    db_session.add(conversation)
    db_session.commit()
    db_session.refresh(conversation)

    message = ChatMessage(
        tenant_id=user.tenant_id,
        conversation_id=conversation.id,
        from_number="+15550001235",
        text="is it in stock?",
        message_id=wamid,
    )
    db_session.add(message)
    db_session.commit()
    db_session.refresh(message)

    body, headers = _signed(_status_delivery(phone_number_id, wamid, "read"))
    read = await client.post("/v1/api/webhooks/whatsapp", content=body, headers=headers)
    assert read.status_code == 200, read.text

    body, headers = _signed(_status_delivery(phone_number_id, wamid, "delivered"))
    late = await client.post("/v1/api/webhooks/whatsapp", content=body, headers=headers)
    assert late.status_code == 200, late.text

    rows = db_session.query(MessageStatus).filter(MessageStatus.message_id == message.id).all()
    assert len(rows) == 1, f"Expected one status row, found {len(rows)}"
    assert rows[0].wa_status == "read", (
        f"A late delivered receipt moved the message back to '{rows[0].wa_status}'. "
        "A customer who has read a message has read it."
    )
