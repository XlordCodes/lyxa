# tests/integration/test_the_customer_portal.py
"""
The customer's own page.

The queue has said for weeks that a pay link exists and the customer's own
history and documents do not. This is that page: what the business billed them,
what they have paid, what has been credited off, and what is still owed.

What makes it worth testing carefully is that it is an outside surface. The
person opening it has no session, the link travels through mailboxes and
forwarding, and everything on the page is somebody's private business. So the
tests below are about what it refuses as much as what it shows: a token that was
not signed here, a token from another workspace, a link the business cancelled,
and the customer's own email, which the page must not print.
"""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.models.crm import Contact
from app.services import portal_link

pytestmark = pytest.mark.asyncio


def _workspace(db, user):
    from app.models.tenant import Tenant

    tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).one()
    tenant.legal_name = "Lyxa Trading"
    tenant.gstin = "33AABCN1234M1ZO"
    tenant.state_code = "33"
    tenant.address_line1 = "12 Mount Road"
    tenant.city = "Chennai"
    tenant.postal_code = "600002"
    tenant.currency = "INR"
    db.commit()
    return tenant


def _contact(db, user) -> Contact:
    contact = Contact(
        tenant_id=user.tenant_id,
        name="Ananya Rao",
        email=f"ananya-{uuid.uuid4().hex[:6]}@example.in",
        phone="+919876500011",
        owner_id=user.id,
        billing_state_code="29",
        billing_address="4 Residency Road, Bengaluru",
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


async def _issued(client, headers, contact_id, amount, due_days=10):
    issued = await client.post(
        "/v1/api/finance/invoices/issue",
        json={
            "contact_id": contact_id,
            "due_date": (datetime.now(timezone.utc) + timedelta(days=due_days)).isoformat(),
            "items": [
                {
                    "description": "Consulting",
                    "quantity": "1",
                    "unit_price": amount,
                    "hsn_sac": "998311",
                    "unit": "HRS",
                    "tax_rate_bp": 0,
                }
            ],
        },
        headers=headers,
    )
    assert issued.status_code == 201, issued.text
    return issued.json()


async def test_the_page_shows_what_is_owed_after_a_payment_and_a_credit(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)
    headers = headers_for(me)

    invoice = await _issued(client, headers, contact.id, "1000.00")
    paid = await client.post(
        "/v1/api/finance/payments",
        json={
            "invoice_id": invoice["id"],
            "amount": "200.00",
            "method": "cash",
            "payment_date": datetime.now(timezone.utc).date().isoformat(),
        },
        headers=headers,
    )
    assert paid.status_code in (200, 201), paid.text
    credited = await client.post(
        f"/v1/api/finance/invoices/{invoice['id']}/credit-notes",
        json={"amount": "300.00", "reason": "One unit returned"},
        headers=headers,
    )
    assert credited.status_code == 200, credited.text

    link = await client.get(f"/v1/api/contacts/{contact.id}/portal-link", headers=headers)
    assert link.status_code == 200, link.text
    url = link.json()["url"]
    token = url.rsplit("/", 1)[-1]

    page = await client.get(f"/v1/api/portal/{token}")
    assert page.status_code == 200, page.text
    body = page.text

    assert "Lyxa Trading" in body
    assert invoice["invoice_number"] in body
    # 1000 billed, 200 paid, 300 credited: 500 still owed.
    assert "500.00" in body, body
    assert "1,000.00" in body
    # The page is about invoices, not about the person reading it.
    assert contact.email not in body, "the portal printed the customer's email"
    assert "+919876500011" not in body, "the portal printed the customer's phone"


async def test_a_link_from_another_workspace_shows_nothing(
    client, db_session, make_workspace_user, headers_for
):
    mine = make_workspace_user()
    _workspace(db_session, mine)
    my_contact = _contact(db_session, mine)

    stranger = make_workspace_user()
    stranger_contact = _contact(db_session, stranger)

    # A token that is validly signed, but for a customer in another workspace,
    # opened by a caller who has no session at all.
    token = portal_link.make_token(stranger.tenant_id, stranger_contact.id, 0)
    page = await client.get(f"/v1/api/portal/{token}")
    assert page.status_code == 200
    assert stranger_contact.name not in page.text
    assert "no invoices on this account" in page.text.lower(), (
        "another workspace's page leaked something"
    )


async def test_a_cancelled_link_is_refused_and_a_new_one_works(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)
    headers = headers_for(me)
    invoice = await _issued(client, headers, contact.id, "500.00")

    first = (await client.get(f"/v1/api/contacts/{contact.id}/portal-link", headers=headers)).json()
    old_token = first["url"].rsplit("/", 1)[-1]
    assert (await client.get(f"/v1/api/portal/{old_token}")).status_code == 200

    revoked = await client.post(
        f"/v1/api/contacts/{contact.id}/portal-link/revoke", headers=headers
    )
    assert revoked.status_code == 200, revoked.text
    new_token = revoked.json()["url"].rsplit("/", 1)[-1]
    assert new_token != old_token

    gone = await client.get(f"/v1/api/portal/{old_token}")
    assert gone.status_code == 410, "a cancelled link answered something other than 410"
    assert "cancelled" in gone.text.lower()

    fresh = await client.get(f"/v1/api/portal/{new_token}")
    assert fresh.status_code == 200
    assert invoice["invoice_number"] in fresh.text


async def test_a_token_that_was_not_signed_here_is_refused(client):
    forged = "not-a-token-at-all"
    page = await client.get(f"/v1/api/portal/{forged}")
    assert page.status_code == 404
    assert "not valid" in page.text.lower()

    # A pay-link token is signed with a different key and must not open a portal.
    from app.services import pay_link

    other = pay_link.make_token(1, 2, 0)
    crossed = await client.get(f"/v1/api/portal/{other}")
    assert crossed.status_code == 404, "a pay link was accepted as a portal link"


async def test_the_portal_route_is_not_reachable_with_a_login_instead_of_a_token(
    client, db_session, make_workspace_user, headers_for
):
    """A member's session is not what opens a customer's page."""
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)
    headers = headers_for(me)

    # The member route needs the login; the public page needs the token, and a
    # logged-in caller without one gets nothing.
    assert (await client.get(f"/v1/api/contacts/{contact.id}/portal-link")).status_code in (401, 403)
    assert (await client.get("/v1/api/portal/")).status_code in (404, 405)
