# tests/integration/test_pay_link_revoke.py
"""
A pay link the business called back.

What is guarded, and why each one matters:

- a cancelled link stops working, on the page and on the checkout post. The
  whole reason a business cancels a link is that the wrong person has it, so a
  link that still takes money is the failure that matters;
- a cancelled link says it was cancelled. "This link is not valid" sends the
  customer to check their mail client for a fault that is not there, when the
  next step is to ask for a new link;
- the replacement works. Cancelling and then sending the same broken URL is not
  a fix, so the revoke answer carries the new link and that one pays;
- a link minted before versions existed keeps working until it is cancelled.
  Every link already in a customer's inbox was minted by the old code;
- an invoice that is paid or cancelled has no link to call back, and the answer
  says which of those it is rather than pretending the link was cancelled.
"""

import base64
import hashlib
import hmac
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.auth import User
from app.models.crm import Contact
from app.models.finance import Invoice, Payment
from app.models.tenant import Tenant
from app.services import pay_link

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


def _invoice(db: Session, tenant_id: int, *, total="11800.00", status="sent") -> Invoice:
    contact = Contact(
        tenant_id=tenant_id,
        name="Priya Raman",
        email=f"p_{uuid.uuid4().hex[:6]}@example.com",
        owner_id=(
            db.query(User).filter(User.tenant_id == tenant_id).first().id
            if db.query(User).filter(User.tenant_id == tenant_id).first()
            else None
        ),
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    invoice = Invoice(
        tenant_id=tenant_id,
        contact_id=contact.id,
        total_amount=Decimal(total),
        currency="INR",
        status=status,
        document_number="INV/2026-27/0011",
        due_date=datetime.now(timezone.utc) + timedelta(days=10),
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice


async def _connect(client: AsyncClient, headers) -> None:
    connected = await client.put(
        "/v1/api/finance/payments-provider",
        json={"key_id": "rzp_test_FAKE_KEY_FOR_TESTS", "key_secret": SECRET},
        headers=headers,
    )
    assert connected.status_code == 200, connected.text


def _legacy_token(tenant_id: int, invoice_id: int) -> str:
    """A token exactly as the code minted it before versions existed."""
    secret = hashlib.sha256(f"pay-link:{__import__('app.core.config', fromlist=['settings']).settings.JWT_SECRET_KEY}".encode()).digest()
    payload = f"pay.{tenant_id}.{invoice_id}"
    signature = hmac.new(secret, payload.encode(), hashlib.sha256).hexdigest()[:32]
    raw = f"{payload}.{signature}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


async def test_a_cancelled_link_is_refused_on_the_page_and_at_the_checkout(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    me = make_workspace_user(role="admin")
    headers = headers_for(me)
    tenant = db_session.get(Tenant, me.tenant_id)
    invoice = _invoice(db_session, tenant.id)
    await _connect(client, headers)

    before = await client.get(f"/v1/api/finance/invoices/{invoice.id}/pay-link", headers=headers)
    token = before.json()["url"].rsplit("/", 1)[-1]
    assert (await client.get(f"/v1/api/pay/{token}")).status_code == 200

    revoked = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/pay-link/revoke", headers=headers
    )
    assert revoked.status_code == 200, revoked.text

    page = await client.get(f"/v1/api/pay/{token}")
    assert page.status_code == 410, page.text
    assert "cancelled" in page.text.lower()
    # The invalid-link sentence is about a mistyped URL. Saying that here would
    # send the customer to look for a fault in their mail client.
    assert "shortened or edited" not in page.text.lower()

    checkout = await client.post(f"/v1/api/pay/{token}/start")
    assert checkout.status_code == 410, checkout.text
    assert "cancelled" in checkout.text.lower()


async def test_the_replacement_link_works(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    me = make_workspace_user(role="admin")
    headers = headers_for(me)
    tenant = db_session.get(Tenant, me.tenant_id)
    invoice = _invoice(db_session, tenant.id)
    await _connect(client, headers)

    revoked = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/pay-link/revoke", headers=headers
    )
    assert revoked.status_code == 200, revoked.text
    new_token = revoked.json()["url"].rsplit("/", 1)[-1]

    page = await client.get(f"/v1/api/pay/{new_token}")
    assert page.status_code == 200, page.text
    assert "INR 11,800.00" in page.text
    assert pay_link.read_token(new_token)[2] == 1


async def test_a_link_minted_before_versions_existed_works_until_it_is_cancelled(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    # Every link already in a customer's inbox came from the old code. It has no
    # version field, and it has to keep working - until the business cancels it.
    me = make_workspace_user(role="admin")
    headers = headers_for(me)
    tenant = db_session.get(Tenant, me.tenant_id)
    invoice = _invoice(db_session, tenant.id)
    await _connect(client, headers)

    legacy = _legacy_token(tenant.id, invoice.id)
    assert (await client.get(f"/v1/api/pay/{legacy}")).status_code == 200

    await client.post(f"/v1/api/finance/invoices/{invoice.id}/pay-link/revoke", headers=headers)

    gone = await client.get(f"/v1/api/pay/{legacy}")
    assert gone.status_code == 410, gone.text


async def test_a_paid_invoice_has_no_link_to_cancel(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    me = make_workspace_user(role="admin")
    headers = headers_for(me)
    tenant = db_session.get(Tenant, me.tenant_id)
    invoice = _invoice(db_session, tenant.id)
    await _connect(client, headers)
    db_session.add(
        Payment(
            tenant_id=tenant.id,
            invoice_id=invoice.id,
            amount=Decimal("11800.00"),
            method="bank_transfer",
            reference_id=f"ref-{uuid.uuid4().hex[:8]}",
        )
    )
    invoice.status = "paid"
    db_session.commit()

    refused = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/pay-link/revoke", headers=headers
    )

    assert refused.status_code == 409, refused.text
    assert "already paid" in refused.json()["error"]["message"]


async def test_a_cancelled_invoice_says_it_was_cancelled_not_that_the_link_was(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    me = make_workspace_user(role="admin")
    headers = headers_for(me)
    tenant = db_session.get(Tenant, me.tenant_id)
    invoice = _invoice(db_session, tenant.id, status="cancelled")
    await _connect(client, headers)

    refused = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/pay-link/revoke", headers=headers
    )

    assert refused.status_code == 409, refused.text
    message = refused.json()["error"]["message"]
    assert "invoice was cancelled" in message
    assert "pay link to cancel" in message


async def test_cancelling_records_who_did_it_and_which_version_died(
    client: AsyncClient, db_session: Session, make_workspace_user, headers_for
):
    from app.models.audit import AuditLog

    me = make_workspace_user(role="admin")
    headers = headers_for(me)
    tenant = db_session.get(Tenant, me.tenant_id)
    invoice = _invoice(db_session, tenant.id)
    await _connect(client, headers)

    await client.post(f"/v1/api/finance/invoices/{invoice.id}/pay-link/revoke", headers=headers)

    row = (
        db_session.query(AuditLog)
        .filter(AuditLog.entity == "Invoice", AuditLog.entity_id == invoice.id)
        .order_by(AuditLog.id.desc())
        .first()
    )
    assert row is not None
    assert row.action == "pay_link_revoked"
    assert row.actor_id == me.id
    assert row.changes["pay_link_version"] == {"old": 0, "new": 1}
