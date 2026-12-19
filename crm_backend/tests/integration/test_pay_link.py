# tests/integration/test_pay_link.py
"""
The link a customer opens to pay an invoice.

What is guarded, and why each one matters:

- the token names one invoice in one workspace, and editing it gets nowhere. A
  pay link travels through mailboxes, so it is the one URL in this product a
  stranger will try to edit;
- an unsubscribe token is not a pay link, and a pay link is not an unsubscribe.
  They are both signed with the app's secret, so the purpose word and the derived
  key are the only thing keeping one from doing the other's job;
- the page states the truth: paid, cancelled, and still owed all say so, and an
  invoice that is paid shows no amount to pay;
- it shows nothing about the person being billed. Name, phone and email stay off
  the page: whoever holds the link holds only the invoice.
"""

import base64
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.crm import Contact
from app.models.finance import Invoice, Payment
from app.models.auth import User
from app.models.tenant import Tenant
from app.services import pay_link
from app.services.unsubscribe import make_token as unsubscribe_token

pytestmark = pytest.mark.asyncio


def _tenant(db: Session, name="Chennai Print Works") -> Tenant:
    tenant = Tenant(name=f"{name} {uuid.uuid4().hex[:6]}")
    tenant.legal_name = name
    tenant.currency = "INR"
    db.add(tenant)
    db.commit()
    db.refresh(tenant)
    return tenant


def _owner(db: Session, tenant_id: int) -> User:
    user = User(
        email=f"owner_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="x",
        name="Owner",
        tenant_id=tenant_id,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _invoice(db: Session, tenant_id: int, *, total="11800.00", status="issued", due=None) -> Invoice:
    contact = Contact(
        tenant_id=tenant_id,
        name="Priya Raman",
        email=f"priya_{uuid.uuid4().hex[:6]}@example.com",
        phone="+919876543210",
        owner_id=_owner(db, tenant_id).id,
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
        document_number="INV/2026-27/0007",
        due_date=due or (datetime.now(timezone.utc) + timedelta(days=10)),
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice


def _pay(db: Session, invoice: Invoice, amount: str) -> None:
    db.add(
        Payment(
            tenant_id=invoice.tenant_id,
            invoice_id=invoice.id,
            amount=Decimal(amount),
            method="bank_transfer",
            reference_id=f"ref-{uuid.uuid4().hex[:8]}",
        )
    )
    db.commit()
    db.refresh(invoice)


async def test_the_link_shows_what_is_still_owed(client: AsyncClient, db_session: Session):
    tenant = _tenant(db_session)
    invoice = _invoice(db_session, tenant.id)
    _pay(db_session, invoice, "1800.00")

    token = pay_link.make_token(tenant.id, invoice.id)
    response = await client.get(f"/v1/api/pay/{token}")

    assert response.status_code == 200, response.text
    body = response.text
    # The amount still due, not the invoice total: a part-paid invoice that
    # asks for the full amount is a customer paying twice.
    assert "INR 10,000.00" in body
    assert "INV/2026-27/0007" in body
    assert "Chennai Print Works" in body


async def test_an_edited_token_reads_as_an_invalid_link(client: AsyncClient, db_session: Session):
    tenant = _tenant(db_session)
    invoice = _invoice(db_session, tenant.id)
    token = pay_link.make_token(tenant.id, invoice.id)

    # The signature changed, deterministically. Flipping the token's last
    # character is not a valid way to do this: base64url ignores the spare bits
    # of a final partial group, so some last-character edits decode to the very
    # same bytes and the token still verifies. That is a property of base64, not
    # a hole in the signature - but a test that relies on it fails one run in
    # several and blames the wrong thing.
    padded = token + "=" * (-len(token) % 4)
    purpose, tenant_id, invoice_id, version, signature = base64.urlsafe_b64decode(padded).decode().split(".")
    forged = "0" * len(signature) if signature[0] != "0" else "1" * len(signature)
    tampered = base64.urlsafe_b64encode(
        f"{purpose}.{tenant_id}.{invoice_id}.{version}.{forged}".encode()
    ).decode().rstrip("=")
    assert tampered != token

    response = await client.get(f"/v1/api/pay/{tampered}")
    assert response.status_code == 404
    assert "not valid" in response.text.lower()

    # And a token for another invoice id, re-signed by nobody, is refused too.
    forged = pay_link.make_token(tenant.id, invoice.id + 1)
    assert (await client.get(f"/v1/api/pay/{forged}")).status_code == 404


async def test_an_unsubscribe_token_is_not_a_pay_link(client: AsyncClient, db_session: Session):
    """
    Both are signed with the same app secret. The purpose word is the only thing
    that stops a marketing unsubscribe link from showing what somebody owes.
    """
    tenant = _tenant(db_session)
    invoice = _invoice(db_session, tenant.id)

    token = unsubscribe_token(tenant.id, invoice.contact_id, "email")
    response = await client.get(f"/v1/api/pay/{token}")
    assert response.status_code == 404
    assert "not valid" in response.text.lower()


async def test_a_pay_link_is_not_an_unsubscribe_token(db_session: Session):
    tenant = _tenant(db_session)
    invoice = _invoice(db_session, tenant.id)
    token = pay_link.make_token(tenant.id, invoice.id)

    from app.services.unsubscribe import UnsubscribeError, read_token

    with pytest.raises(UnsubscribeError):
        read_token(token)


async def test_a_paid_invoice_says_so_and_asks_for_nothing(client: AsyncClient, db_session: Session):
    tenant = _tenant(db_session)
    invoice = _invoice(db_session, tenant.id, total="5000.00")
    _pay(db_session, invoice, "5000.00")

    token = pay_link.make_token(tenant.id, invoice.id)
    body = (await client.get(f"/v1/api/pay/{token}")).text

    assert "paid in full" in body.lower()
    assert "INR 5,000.00" in body
    assert "still due" not in body.lower()


async def test_a_cancelled_invoice_says_there_is_nothing_to_pay(client: AsyncClient, db_session: Session):
    tenant = _tenant(db_session)
    invoice = _invoice(db_session, tenant.id, status="cancelled")

    token = pay_link.make_token(tenant.id, invoice.id)
    body = (await client.get(f"/v1/api/pay/{token}")).text

    assert "cancelled" in body.lower()
    assert "nothing to pay" in body.lower()


async def test_the_page_carries_nothing_about_the_person_billed(client: AsyncClient, db_session: Session):
    """
    Whoever holds the link holds only the invoice. The customer's name, phone and
    email are not on it, because a pay link is forwarded, previewed and archived.
    """
    tenant = _tenant(db_session)
    invoice = _invoice(db_session, tenant.id)
    contact = db_session.get(Contact, invoice.contact_id)

    token = pay_link.make_token(tenant.id, invoice.id)
    body = (await client.get(f"/v1/api/pay/{token}")).text

    assert contact.name not in body
    assert contact.email not in body
    assert contact.phone not in body


async def test_a_token_for_another_workspace_invoice_finds_nothing(client: AsyncClient, db_session: Session):
    mine = _tenant(db_session, "Mine")
    theirs = _tenant(db_session, "Theirs")
    their_invoice = _invoice(db_session, theirs.id)

    # A token that names the other workspace's invoice, but my workspace.
    token = pay_link.make_token(mine.id, their_invoice.id)
    response = await client.get(f"/v1/api/pay/{token}")
    assert response.status_code == 404


async def test_the_pay_button_posts_to_a_route_that_exists(
    client: AsyncClient, db_session: Session, monkeypatch
):
    """The button on the page has to reach the route that starts a payment.

    The class: a control whose target does not exist. The form's action was a
    bare "start", which a browser resolves against the page's URL - and the pay
    link has no trailing slash, so /v1/api/pay/<token> + "start" became
    /v1/api/pay/start. That is not a route, so the one control a customer uses to
    pay answered 405 in JSON. Every test of the checkout posted to the route
    directly and never asked what the page's own button pointed at.

    This reads the action out of the rendered page and posts to the path the
    browser would use, so a form that points anywhere else fails here.
    """
    import re

    from app.integrations import razorpay_client

    tenant = _tenant(db_session)
    # The page only draws the pay button when the workspace can take payment.
    tenant.payments_provider = "razorpay"
    tenant.payments_key_id = "rzp_test_FAKE_KEY_FOR_TESTS"
    tenant.payments_key_secret = "FAKE_PROVIDER_SECRET_FOR_TESTS"
    db_session.commit()
    invoice = _invoice(db_session, tenant.id)
    token = pay_link.make_token(tenant.id, invoice.id)

    page = await client.get(f"/v1/api/pay/{token}")
    assert page.status_code == 200, page.text
    action = re.search(r'<form method="post" action="([^"]+)"', page.text)
    assert action is not None, "the page has no pay form"
    target = action.group(1)
    assert target.endswith(f"/pay/{token}/start"), target

    ordered = {}

    def fake_order(**kwargs):
        ordered.update(kwargs)
        return {"id": "order_test_1", "amount": kwargs["amount_paise"], "currency": "INR"}

    monkeypatch.setattr(razorpay_client, "create_order", fake_order)

    posted = await client.post(f"/v1/api/pay/{token}/start")
    assert posted.status_code == 200, posted.text
    assert ordered.get("amount_paise") == 1180000
