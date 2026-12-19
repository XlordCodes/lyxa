# tests/integration/test_payments_provider_settings.py
"""
Connecting the workspace's Razorpay account, and where the pay link appears.

What is guarded, and why each one matters:

- a secret goes in and never comes back, in any response and in the audit trail.
  A change log that quotes a key secret is a second copy of the secret in a table
  nobody thought of as secret;
- the screen can be honest with nothing in it: the read says what is missing and
  gives the webhook URL to paste, so the empty state is not an empty form;
- the pay link exists only when the workspace can take payment, and it names one
  invoice in one workspace;
- the invoice email and the reminder email carry the link when the workspace can
  take payment and say nothing about it when it cannot.
"""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.auth import User
from app.models.crm import Contact
from app.models.finance import Invoice
from app.models.tenant import Tenant
from app.services import dunning, pay_link

pytestmark = pytest.mark.asyncio

SECRET = "FAKE_PROVIDER_SECRET_FOR_TESTS"


def _tenant(db: Session, name="Chennai Print Works") -> Tenant:
    tenant = Tenant(name=f"{name} {uuid.uuid4().hex[:6]}")
    tenant.legal_name = name
    tenant.currency = "INR"
    db.add(tenant)
    db.commit()
    db.refresh(tenant)
    return tenant


def _user(db: Session, tenant_id: int, role="member") -> User:
    user = User(
        email=f"u_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="x",
        name="Owner",
        tenant_id=tenant_id,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _invoice(db: Session, tenant: Tenant, *, total="11800.00") -> Invoice:
    contact = Contact(
        tenant_id=tenant.id,
        name="Priya Raman",
        email=f"p_{uuid.uuid4().hex[:6]}@example.com",
        owner_id=_user(db, tenant.id).id,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    invoice = Invoice(
        tenant_id=tenant.id,
        contact_id=contact.id,
        total_amount=Decimal(total),
        currency="INR",
        status="issued",
        invoice_number="INV/2026-27/0011",
        recipient_name="Priya Raman",
        due_date=datetime.now(timezone.utc) + timedelta(days=5),
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice


async def test_a_workspace_with_nothing_connected_is_told_what_is_missing(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    me = make_workspace_user(role="admin")

    response = await client.get("/v1/api/finance/payments-provider", headers=headers_for(me))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["connected"] is False
    assert body["key_id"] is None
    assert body["key_secret_set"] is False
    assert body["webhook_secret_set"] is False
    # The URL to paste into Razorpay, with the token left as a placeholder: the
    # workspace pastes one URL, not one per invoice.
    assert body["webhook_url"].endswith("/v1/api/pay/{token}/webhook")
    # There is no field a secret could be echoed in.
    assert set(body) == {
        "provider", "key_id", "connected", "key_secret_set", "webhook_secret_set", "webhook_url",
    }


async def test_a_secret_goes_in_and_never_comes_back(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    from app.models.audit import AuditLog

    me = make_workspace_user(role="admin")

    put = await client.put(
        "/v1/api/finance/payments-provider",
        json={"key_id": "rzp_test_FAKE_KEY_FOR_TESTS", "key_secret": SECRET, "webhook_secret": "whsec_abc123"},
        headers=headers_for(me),
    )
    assert put.status_code == 200, put.text
    assert put.json()["connected"] is True
    assert put.json()["key_id"] == "rzp_test_FAKE_KEY_FOR_TESTS"
    assert SECRET not in put.text

    read = await client.get("/v1/api/finance/payments-provider", headers=headers_for(me))
    assert read.json()["key_secret_set"] is True
    assert read.json()["webhook_secret_set"] is True
    assert SECRET not in read.text
    assert "whsec_abc123" not in read.text

    rows = (
        db_session.query(AuditLog)
        .filter(AuditLog.tenant_id == me.tenant_id, AuditLog.action == "payments_provider_connected")
        .all()
    )
    assert len(rows) == 1
    assert SECRET not in str(rows[0].changes)
    assert "whsec_abc123" not in str(rows[0].changes)


async def test_connecting_without_a_secret_is_refused(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    me = make_workspace_user(role="admin")

    response = await client.put(
        "/v1/api/finance/payments-provider",
        json={"key_id": "rzp_test_FAKE_KEY_FOR_TESTS"},
        headers=headers_for(me),
    )

    assert response.status_code == 400, response.text
    assert "key secret" in response.json()["error"]["message"].lower()


async def test_updating_only_the_webhook_secret_keeps_the_key(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    me = make_workspace_user(role="admin")
    headers = headers_for(me)
    await client.put(
        "/v1/api/finance/payments-provider",
        json={"key_id": "rzp_test_FAKE_KEY_FOR_TESTS", "key_secret": SECRET, "webhook_secret": "whsec_one"},
        headers=headers,
    )

    again = await client.put(
        "/v1/api/finance/payments-provider",
        json={"key_id": "rzp_test_FAKE_KEY_FOR_TESTS", "webhook_secret": "whsec_two"},
        headers=headers,
    )

    assert again.status_code == 200, again.text
    assert again.json()["connected"] is True
    tenant = db_session.get(Tenant, me.tenant_id)
    db_session.refresh(tenant)
    assert tenant.payments_webhook_secret == "whsec_two"
    assert tenant.payments_key_secret == SECRET


async def test_a_viewer_cannot_read_or_connect_the_provider(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    owner = make_workspace_user(role="admin")
    viewer = make_workspace_user(role="viewer", tenant_id=owner.tenant_id)

    read = await client.get("/v1/api/finance/payments-provider", headers=headers_for(viewer))
    assert read.status_code == 403

    put = await client.put(
        "/v1/api/finance/payments-provider",
        json={"key_id": "rzp_test_FAKE_KEY_FOR_TESTS", "key_secret": SECRET},
        headers=headers_for(viewer),
    )
    assert put.status_code == 403


async def test_disconnecting_forgets_everything_and_stops_new_links(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    me = make_workspace_user(role="admin")
    headers = headers_for(me)
    invoice = _invoice(db_session, db_session.get(Tenant, me.tenant_id))
    await client.put(
        "/v1/api/finance/payments-provider",
        json={"key_id": "rzp_test_FAKE_KEY_FOR_TESTS", "key_secret": SECRET},
        headers=headers,
    )

    gone = await client.delete("/v1/api/finance/payments-provider", headers=headers)

    assert gone.status_code == 200, gone.text
    assert gone.json()["connected"] is False
    tenant = db_session.get(Tenant, me.tenant_id)
    db_session.refresh(tenant)
    assert tenant.payments_key_secret is None
    assert tenant.payments_key_id is None

    link = await client.get(f"/v1/api/finance/invoices/{invoice.id}/pay-link", headers=headers)
    assert link.status_code == 409, link.text
    assert "not connected a payment provider" in link.json()["error"]["message"]


async def test_the_pay_link_names_one_invoice_in_one_workspace(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    me = make_workspace_user(role="admin")
    headers = headers_for(me)
    invoice = _invoice(db_session, db_session.get(Tenant, me.tenant_id))
    await client.put(
        "/v1/api/finance/payments-provider",
        json={"key_id": "rzp_test_FAKE_KEY_FOR_TESTS", "key_secret": SECRET},
        headers=headers,
    )

    link = await client.get(f"/v1/api/finance/invoices/{invoice.id}/pay-link", headers=headers)

    assert link.status_code == 200, link.text
    url = link.json()["url"]
    token = url.rsplit("/", 1)[-1]
    assert pay_link.read_token(token) == (me.tenant_id, invoice.id, 0)

    # Another workspace's invoice is not found, not linked.
    stranger = make_workspace_user(role="admin")
    foreign = await client.get(
        f"/v1/api/finance/invoices/{invoice.id}/pay-link", headers=headers_for(stranger)
    )
    assert foreign.status_code == 404


async def test_the_invoice_email_carries_the_link_only_when_connected(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for, monkeypatch
):
    from app.services import invoice_email
    from app.services.email_service import Emailer

    me = make_workspace_user(role="admin")
    headers = headers_for(me)
    tenant = db_session.get(Tenant, me.tenant_id)
    invoice = _invoice(db_session, tenant)

    seen = {}

    def fake_send(self, **kwargs):
        seen.update(kwargs)

    monkeypatch.setattr(Emailer, "send_mail", fake_send)
    monkeypatch.setattr(invoice_email, "render_pdf", lambda document: b"%PDF-1.4\n%%EOF\n")

    invoice_email.send(
        db_session, tenant_id=me.tenant_id, invoice_id=invoice.id, to_email="buyer@example.com"
    )
    assert seen["context"]["pay_url"] is None, "a workspace with no provider sent a pay link"

    await client.put(
        "/v1/api/finance/payments-provider",
        json={"key_id": "rzp_test_FAKE_KEY_FOR_TESTS", "key_secret": SECRET},
        headers=headers,
    )
    db_session.expire_all()
    seen.clear()
    invoice_email.send(
        db_session, tenant_id=me.tenant_id, invoice_id=invoice.id, to_email="buyer@example.com"
    )
    assert seen["context"]["pay_url"], "a connected workspace sent no pay link"
    assert "/v1/api/pay/" in seen["context"]["pay_url"]


async def test_the_reminder_email_carries_the_link_only_when_connected(
    db_session: Session, make_workspace_user, monkeypatch
):
    from app.services import invoice_reminder_email
    from app.services.email_service import Emailer

    me = make_workspace_user(role="admin")
    tenant = db_session.get(Tenant, me.tenant_id)
    tenant.dunning_enabled = True
    db_session.commit()
    invoice = _invoice(db_session, tenant)
    # Nine days late: the day-7 step is the newest that has arrived, so the first
    # run has something to send.
    invoice.due_date = datetime.now(timezone.utc) - timedelta(days=9)
    db_session.commit()

    seen = {}
    monkeypatch.setattr(Emailer, "send_mail", lambda self, **kwargs: seen.update(kwargs))
    monkeypatch.setattr(
        invoice_reminder_email, "render_pdf", lambda document: b"%PDF-1.4\n%%EOF\n"
    )

    dunning.run(db_session, me.tenant_id, datetime.now(timezone.utc))
    assert seen["context"]["pay_url"] is None

    tenant.payments_provider = "razorpay"
    tenant.payments_key_id = "rzp_test_FAKE_KEY_FOR_TESTS"
    tenant.payments_key_secret = SECRET
    db_session.commit()
    seen.clear()

    # A new due date, so the same step goes out again rather than being skipped.
    invoice = db_session.query(Invoice).filter(Invoice.tenant_id == me.tenant_id).first()
    invoice.due_date = datetime.now(timezone.utc) - timedelta(days=31)
    db_session.commit()

    dunning.run(db_session, me.tenant_id, datetime.now(timezone.utc))
    assert seen["context"]["pay_url"], "a connected workspace's reminder carried no pay link"
