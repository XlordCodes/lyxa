# tests/integration/test_pay_provider.py
"""
Taking the money: the order, the signed webhook, and what is never trusted.

The rules here are the difference between a pay page and a way to lose money:

- a workspace with no provider is told so, and is not shown a button that fails;
- the order is created for what is still owed, in paise, for one invoice;
- the browser coming back from checkout proves nothing. Only a webhook whose
  signature matches the workspace's own webhook secret marks an invoice paid;
- a replayed webhook is a no-op, because the payment carries the provider's id as
  its reference and the payment path is idempotent on it;
- an authorised or failed payment is acknowledged and ignored: neither is money.
"""

import hashlib
import hmac
import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.integrations import razorpay_client
from app.models.crm import Contact
from app.models.finance import Invoice, Payment
from app.models.auth import User
from app.models.tenant import Tenant
from app.services import pay_link

pytestmark = pytest.mark.asyncio

WEBHOOK_SECRET = "whsec_test_secret"


def _tenant(db: Session, *, configured: bool = True) -> Tenant:
    tenant = Tenant(name=f"Printer {uuid.uuid4().hex[:6]}")
    tenant.legal_name = "Chennai Print Works"
    tenant.currency = "INR"
    if configured:
        tenant.payments_provider = "razorpay"
        tenant.payments_key_id = "rzp_test_key"
        tenant.payments_key_secret = "rzp_test_secret"
        tenant.payments_webhook_secret = WEBHOOK_SECRET
    db.add(tenant)
    db.commit()
    db.refresh(tenant)
    return tenant


def _owner(db: Session, tenant_id: int) -> User:
    user = User(
        email=f"o_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="x",
        name="Owner",
        tenant_id=tenant_id,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _invoice(db: Session, tenant: Tenant, *, total="11800.00", status="issued") -> Invoice:
    contact = Contact(
        tenant_id=tenant.id,
        name="Priya Raman",
        email=f"p_{uuid.uuid4().hex[:6]}@example.com",
        owner_id=_owner(db, tenant.id).id,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    invoice = Invoice(
        tenant_id=tenant.id,
        contact_id=contact.id,
        total_amount=Decimal(total),
        currency="INR",
        status=status,
        invoice_number="INV/2026-27/0009",
        recipient_name="Priya Raman",
        due_date=datetime.now(timezone.utc) + timedelta(days=7),
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice


def _capture_body(invoice_id: int, payment_id: str, amount_paise: int, event="payment.captured") -> bytes:
    return json.dumps(
        {
            "event": event,
            "payload": {
                "payment": {
                    "entity": {
                        "id": payment_id,
                        "amount": amount_paise,
                        "status": "captured",
                        "method": "upi",
                        "notes": {"invoice_id": str(invoice_id), "tenant_id": "1"},
                    }
                }
            },
        }
    ).encode()


def _sign(body: bytes, secret: str = WEBHOOK_SECRET) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


async def test_a_workspace_with_no_provider_is_told_so(app_role_client):
    client, db_session = app_role_client
    tenant = _tenant(db_session, configured=False)
    invoice = _invoice(db_session, tenant)
    token = pay_link.make_token(tenant.id, invoice.id)

    body = (await client.get(f"/v1/api/pay/{token}")).text

    assert "not switched on" in body.lower()
    assert "Pay INR" not in body


async def test_a_configured_workspace_offers_the_amount_still_due(app_role_client):
    client, db_session = app_role_client
    tenant = _tenant(db_session)
    invoice = _invoice(db_session, tenant)
    db_session.add(
        Payment(
            tenant_id=tenant.id,
            invoice_id=invoice.id,
            amount=Decimal("1800.00"),
            method="bank_transfer",
            reference_id=f"ref-{uuid.uuid4().hex[:6]}",
        )
    )
    db_session.commit()
    token = pay_link.make_token(tenant.id, invoice.id)

    body = (await client.get(f"/v1/api/pay/{token}")).text

    assert "Pay INR 10,000.00" in body
    # The button posts to this token's own /start, not to a bare "start": the
    # page URL has no trailing slash, so a relative action resolved to
    # /v1/api/pay/start and the button answered 405. This assertion used to pin
    # the broken value, which is how the defect survived a green suite.
    assert f'action="/v1/api/pay/{token}/start"' in body


async def test_starting_a_payment_orders_the_amount_due_in_paise(
    app_role_client, monkeypatch
):
    client, db_session = app_role_client
    tenant = _tenant(db_session)
    invoice = _invoice(db_session, tenant, total="11800.00")
    token = pay_link.make_token(tenant.id, invoice.id)

    captured = {}

    def fake_order(**kwargs):
        captured.update(kwargs)
        return {"id": "order_TEST123", "amount": kwargs["amount_paise"], "currency": "INR"}

    monkeypatch.setattr(razorpay_client, "create_order", fake_order)

    response = await client.post(f"/v1/api/pay/{token}/start")

    assert response.status_code == 200, response.text
    assert captured["amount_paise"] == 1180000  # rupees to paise, no re-rounding
    assert captured["receipt"] == f"inv-{invoice.id}"
    assert captured["notes"]["invoice_id"] == str(invoice.id)
    assert "order_TEST123" in response.text

    # Nothing is marked paid by starting a payment.
    db_session.refresh(invoice)
    assert invoice.status == "issued"


async def test_a_webhook_with_a_bad_signature_records_nothing(app_role_client):
    client, db_session = app_role_client
    tenant = _tenant(db_session)
    invoice = _invoice(db_session, tenant)
    token = pay_link.make_token(tenant.id, invoice.id)
    body = _capture_body(invoice.id, "pay_TEST1", 1180000)

    response = await client.post(
        f"/v1/api/pay/{token}/webhook",
        content=body,
        headers={"x-razorpay-signature": "not-the-signature", "content-type": "application/json"},
    )

    assert response.status_code == 400
    assert db_session.query(Payment).filter(Payment.invoice_id == invoice.id).count() == 0
    db_session.refresh(invoice)
    assert invoice.status == "issued"


async def test_a_signed_capture_marks_the_invoice_paid(app_role_client):
    client, db_session = app_role_client
    tenant = _tenant(db_session)
    invoice = _invoice(db_session, tenant)
    token = pay_link.make_token(tenant.id, invoice.id)
    body = _capture_body(invoice.id, "pay_TEST2", 1180000)

    response = await client.post(
        f"/v1/api/pay/{token}/webhook",
        content=body,
        headers={"x-razorpay-signature": _sign(body), "content-type": "application/json"},
    )

    assert response.status_code == 200, response.text
    db_session.refresh(invoice)
    assert invoice.status == "paid"
    payments = db_session.query(Payment).filter(Payment.invoice_id == invoice.id).all()
    assert len(payments) == 1
    assert payments[0].reference_id == "pay_TEST2"
    assert Decimal(str(payments[0].amount)) == Decimal("11800.00")


async def test_a_replayed_capture_is_a_no_op(app_role_client):
    client, db_session = app_role_client
    tenant = _tenant(db_session)
    invoice = _invoice(db_session, tenant)
    token = pay_link.make_token(tenant.id, invoice.id)
    body = _capture_body(invoice.id, "pay_TEST3", 1180000)
    headers = {"x-razorpay-signature": _sign(body), "content-type": "application/json"}

    first = await client.post(f"/v1/api/pay/{token}/webhook", content=body, headers=headers)
    second = await client.post(f"/v1/api/pay/{token}/webhook", content=body, headers=headers)

    assert first.status_code == 200 and second.status_code == 200
    assert db_session.query(Payment).filter(Payment.invoice_id == invoice.id).count() == 1


async def test_an_authorised_payment_is_not_money(app_role_client):
    client, db_session = app_role_client
    tenant = _tenant(db_session)
    invoice = _invoice(db_session, tenant)
    token = pay_link.make_token(tenant.id, invoice.id)
    body = _capture_body(invoice.id, "pay_TEST4", 1180000, event="payment.authorized")

    response = await client.post(
        f"/v1/api/pay/{token}/webhook",
        content=body,
        headers={"x-razorpay-signature": _sign(body), "content-type": "application/json"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "ignored"
    db_session.refresh(invoice)
    assert invoice.status == "issued"


async def test_a_capture_over_the_balance_records_the_balance_and_names_the_excess(
    committing_client, fresh_session
):
    client, session = committing_client
    """
    An order is for what was owed when it was created. If another payment lands
    first, the invoice takes what it can and the excess is named in the audit
    trail for the workspace to refund - it is not silently dropped, and the
    invoice is not left open with money sitting at the provider.

    Every read here goes through a second connection, because the money row and
    the audit row are only worth anything if they were committed. Through the
    shared transaction this test passed with the commit deleted: it was reading
    the app's own uncommitted work.
    """
    from sqlalchemy import text

    client, session = committing_client
    tenant = _tenant(session)
    invoice = _invoice(session, tenant, total="1000.00")
    token = pay_link.make_token(tenant.id, invoice.id)
    body = _capture_body(invoice.id, "pay_TEST5", 150000)  # 1,500 against 1,000

    response = await client.post(
        f"/v1/api/pay/{token}/webhook",
        content=body,
        headers={"x-razorpay-signature": _sign(body), "content-type": "application/json"},
    )
    assert response.status_code == 200, response.text

    reader = fresh_session()
    status = reader.execute(
        text("SELECT status FROM invoices WHERE id = :id"), {"id": invoice.id}
    ).scalar()
    assert status == "paid"

    amounts = reader.execute(
        text("SELECT amount FROM payments WHERE invoice_id = :id ORDER BY id"), {"id": invoice.id}
    ).scalars().all()
    assert len(amounts) == 1, amounts
    assert Decimal(str(amounts[0])) == Decimal("1000.00")

    changes = reader.execute(
        text(
            "SELECT changes FROM audit_logs WHERE entity = 'Invoice' AND entity_id = :id "
            "AND action = 'provider_payment_over_balance' ORDER BY id"
        ),
        {"id": invoice.id},
    ).scalars().all()
    assert len(changes) == 1, f"no committed row naming the excess: {changes}"
    assert "pay_TEST5" in str(changes[0])


async def test_the_policy_hides_another_workspaces_invoice_from_the_app_role(app_role_client):
    """The policy itself, not the pay route's own scoping.

    The pay page reads an invoice from a token alone, so it uses the identity
    session with the cross-tenant bypass the product declares - which is why the
    tests above pass under the app role. That says nothing about the ordinary
    session: with a tenant set, another workspace's invoice must be invisible to
    it, and its own must not be.
    """
    from sqlalchemy import text

    from tests.conftest import app_role_sessionmaker

    _, owner_session = app_role_client
    mine = _tenant(owner_session)
    theirs = _tenant(owner_session)
    my_invoice = _invoice(owner_session, mine)
    their_invoice = _invoice(owner_session, theirs)

    engine, Session = app_role_sessionmaker()
    try:
        with Session() as db:
            db.execute(
                text("SELECT set_config('app.current_tenant', :tenant, true)"),
                {"tenant": str(mine.id)},
            )
            seen = db.execute(
                text("SELECT count(*) FROM invoices WHERE id = :id"),
                {"id": my_invoice.id},
            ).scalar()
            hidden = db.execute(
                text("SELECT count(*) FROM invoices WHERE id = :id"),
                {"id": their_invoice.id},
            ).scalar()
    finally:
        engine.dispose()

    assert seen == 1, "the app role cannot see this workspace's own invoice"
    assert hidden == 0, (
        "the app role read another workspace's invoice with its own tenant set: "
        f"{hidden}. Row level security is not enforcing the policy."
    )
