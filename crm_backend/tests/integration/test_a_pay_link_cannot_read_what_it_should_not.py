# tests/integration/test_a_pay_link_cannot_read_what_it_should_not.py
"""
What a public pay link is allowed to reach, measured rather than assumed.

A pay link is opened by a stranger, so the route behind it runs on the identity
session - the one that declares the cross-tenant bypass, because it has to find
an invoice from a token alone. That makes the token the only thing between a
stranger and every invoice in the database, and this file pins the three
properties that has to mean:

1. the token cannot be guessed or edited: it carries an HMAC-SHA256 signature
   truncated to 128 bits, and any change to the payload or the signature is
   refused;
2. the bypass query is constrained by the token, not broad: it asks for one id
   in one workspace, both taken from the signed payload;
3. the states a link should not serve are answered, not served: a cancelled
   invoice says so and offers no button, a paid invoice says so, and a token for
   one workspace cannot read another workspace's invoice.

What it does not do: the token has no expiry, so a leaked link keeps working
until the app's signing secret is rotated, which invalidates every link in every
workspace at once. That is the design in app/services/pay_link.py, stated here so
nobody reads these tests as "the link expires".
"""

import uuid
from decimal import Decimal

import pytest

from app.models.finance import Invoice
from app.services import pay_link

pytestmark = pytest.mark.asyncio


def _invoice(db, tenant, *, status="issued", total="1180.00") -> Invoice:
    from app.models.crm import Contact

    contact = Contact(
        tenant_id=tenant.id,
        name="Pay Buyer",
        email=f"pay_{uuid.uuid4().hex[:6]}@example.com",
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
        invoice_number=f"INV/PAY/{uuid.uuid4().hex[:4]}",
        recipient_name="Pay Buyer",
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice


def test_the_token_carries_a_hundred_and_twenty_eight_bit_signature(app_role_client):
    """The number, not a claim about it."""
    _, owner_session = app_role_client
    from app.models.tenant import Tenant

    tenant = Tenant(name=f"Pay {uuid.uuid4().hex[:6]}", currency="INR")
    owner_session.add(tenant)
    owner_session.commit()
    owner_session.refresh(tenant)
    invoice = _invoice(owner_session, tenant)

    token = pay_link.make_token(tenant.id, invoice.id)
    decoded = pay_link.base64.urlsafe_b64decode(
        token + "=" * (-len(token) % 4)
    ).decode()
    *_, signature = decoded.split(".")

    assert len(signature) == 32, signature
    assert all(c in "0123456789abcdef" for c in signature), signature
    # 32 hex characters is 128 bits. Guessing one is not a matter of effort.
    assert len(signature) * 4 == 128


@pytest.mark.parametrize("field", [0, 1, 2, 3])
def test_editing_any_field_of_the_token_is_refused(app_role_client, field):
    _, owner_session = app_role_client
    from app.models.tenant import Tenant

    tenant = Tenant(name=f"Pay {uuid.uuid4().hex[:6]}", currency="INR")
    owner_session.add(tenant)
    owner_session.commit()
    owner_session.refresh(tenant)
    invoice = _invoice(owner_session, tenant)

    token = pay_link.make_token(tenant.id, invoice.id)
    decoded = pay_link.base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode()
    parts = decoded.split(".")
    # Bump the field: a different workspace, a different invoice, a different
    # purpose word or a different signature, all with the old signature attached.
    parts[field] = parts[field][:-1] + ("0" if parts[field][-1] != "0" else "1")
    forged = pay_link.base64.urlsafe_b64encode(".".join(parts).encode()).decode().rstrip("=")

    with pytest.raises(pay_link.PayLinkError):
        pay_link.read_token(forged)


async def test_a_token_cannot_read_another_workspaces_invoice(app_role_client):
    """The bypass is scoped by the token's own workspace, not by the caller.

    A token naming this workspace and another workspace's invoice is correctly
    signed - it is minted here - and it still finds nothing, because the query
    asks for that invoice id in that workspace. The pair cannot be mixed.
    """
    client, owner_session = app_role_client
    from app.models.tenant import Tenant

    mine = Tenant(name=f"Pay {uuid.uuid4().hex[:6]}", currency="INR")
    theirs = Tenant(name=f"Pay {uuid.uuid4().hex[:6]}", currency="INR")
    owner_session.add_all([mine, theirs])
    owner_session.commit()
    owner_session.refresh(mine)
    owner_session.refresh(theirs)
    my_invoice = _invoice(owner_session, mine)
    their_invoice = _invoice(owner_session, theirs)

    crossed = pay_link.make_token(mine.id, their_invoice.id)
    page = await client.get(f"/v1/api/pay/{crossed}")

    assert page.status_code == 404, page.status_code
    assert "not valid" in page.text.lower()

    # The honest token still names its own invoice.
    tenant_id, invoice_id, _version = pay_link.read_token(
        pay_link.make_token(mine.id, my_invoice.id)
    )
    assert (tenant_id, invoice_id) == (mine.id, my_invoice.id)


async def test_a_cancelled_invoice_offers_no_way_to_pay(app_role_client):
    client, owner_session = app_role_client
    from app.models.tenant import Tenant

    tenant = Tenant(
        name=f"Pay {uuid.uuid4().hex[:6]}",
        currency="INR",
        payments_provider="razorpay",
        payments_key_id="rzp_test_key",
        payments_key_secret="rzp_test_secret",
        payments_webhook_secret="whsec_test_secret",
    )
    owner_session.add(tenant)
    owner_session.commit()
    owner_session.refresh(tenant)
    invoice = _invoice(owner_session, tenant, status="cancelled")

    page = await client.get(f"/v1/api/pay/{pay_link.make_token(tenant.id, invoice.id)}")

    body = page.text.lower()
    assert "cancelled" in body
    assert 'action="start"' not in body, "a cancelled invoice still offered a pay button"


async def test_a_paid_invoice_says_so_and_offers_nothing(app_role_client):
    client, owner_session = app_role_client
    from app.models.tenant import Tenant

    tenant = Tenant(
        name=f"Pay {uuid.uuid4().hex[:6]}",
        currency="INR",
        payments_provider="razorpay",
        payments_key_id="rzp_test_key",
        payments_key_secret="rzp_test_secret",
        payments_webhook_secret="whsec_test_secret",
    )
    owner_session.add(tenant)
    owner_session.commit()
    owner_session.refresh(tenant)
    invoice = _invoice(owner_session, tenant, status="paid")

    page = await client.get(f"/v1/api/pay/{pay_link.make_token(tenant.id, invoice.id)}")

    body = page.text.lower()
    assert "paid" in body
    assert 'action="start"' not in body
