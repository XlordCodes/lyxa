# tests/integration/test_quote_freeze_and_discard.py
"""
A quote names a customer, an accepted one does not change, and a draft can go.

Three holes, all found by clicking:

- a quote could be created with no contact ("Nobody yet" in the form), accepted,
  and then never become an invoice, because the conversion needs somebody to
  bill. The refusal named an action the product did not offer.
- an accepted quote could be walked back to draft, edited and re-accepted. The
  one-step edit was refused; the two-step path around it was not, and the
  agreement the customer holds is not what the row says any more.
- a draft quote could not be removed at all. "Declined" was the only way to
  quieten a mistyped one, which records a decision the customer never made.

What this pins: creation requires a contact; a quote already accepted without one
can be given one once, audited, with every amount untouched; accepted is frozen
and a change is a new revision naming the one it supersedes, which the old quote
shows; and a draft can be discarded while a sent or accepted one cannot.
"""

import uuid
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.crm import Contact
from app.models.quote import Quote

pytestmark = pytest.mark.asyncio


def _contact(db: Session, tenant_id: int, owner_id: int, name: str = "Quote Buyer") -> Contact:
    contact = Contact(
        tenant_id=tenant_id,
        name=name,
        email=f"{uuid.uuid4().hex[:8]}@test.com",
        owner_id=owner_id,
        billing_state_code="33",
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


async def _quote(client: AsyncClient, auth_headers: dict, contact_id: int) -> dict:
    response = await client.post(
        "/v1/api/quotes",
        json={
            "contact_id": contact_id,
            "items": [{"description": "Design work", "quantity": "1", "unit_price": "1000.00", "tax_rate_bp": 1800}],
        },
        headers=auth_headers,
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


async def _accept(client: AsyncClient, auth_headers: dict, quote_id: int) -> dict:
    response = await client.patch(
        f"/v1/api/quotes/{quote_id}/status", json={"status": "accepted"}, headers=auth_headers
    )
    assert response.status_code == 200, response.text
    return response.json()


# ---------------------------------------------------------------------------
# 1. A quote is addressed to somebody
# ---------------------------------------------------------------------------


async def test_a_quote_cannot_be_created_without_a_contact(client: AsyncClient, auth_headers: dict):
    response = await client.post(
        "/v1/api/quotes",
        json={"items": [{"description": "Design work", "quantity": "1", "unit_price": "10.00"}]},
        headers=auth_headers,
    )
    assert response.status_code == 422, response.text
    assert "contact_id" in response.text


# ---------------------------------------------------------------------------
# 2. A quote already stuck can be given its customer, once
# ---------------------------------------------------------------------------


async def test_an_accepted_quote_with_no_contact_can_be_given_one_once(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    buyer = _contact(db_session, test_user.tenant_id, test_user.id)
    other = _contact(db_session, test_user.tenant_id, test_user.id, name="Someone Else")
    quote = await _quote(client, auth_headers, buyer.id)
    await _accept(client, auth_headers, quote["id"])

    # The state the old form could produce: accepted, nobody on it.
    db_session.query(Quote).filter(Quote.id == quote["id"]).update({"contact_id": None})
    db_session.commit()

    before = db_session.get(Quote, quote["id"])
    total_before, subtotal_before = before.total_amount, before.subtotal

    response = await client.post(
        f"/v1/api/quotes/{quote['id']}/contact",
        json={"contact_id": buyer.id},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["contact_id"] == buyer.id

    db_session.expire_all()
    after = db_session.get(Quote, quote["id"])
    assert after.total_amount == total_before, "naming the customer changed the total"
    assert after.subtotal == subtotal_before
    assert after.status == "accepted"

    # Once. A second attempt is a change to the agreement, not a fix.
    again = await client.post(
        f"/v1/api/quotes/{quote['id']}/contact",
        json={"contact_id": other.id},
        headers=auth_headers,
    )
    assert again.status_code == 409, again.text
    db_session.expire_all()
    assert db_session.get(Quote, quote["id"]).contact_id == buyer.id


# ---------------------------------------------------------------------------
# 3. Accepted is frozen, and a change is a named revision
# ---------------------------------------------------------------------------


async def test_an_accepted_quote_cannot_walk_back_to_draft(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    buyer = _contact(db_session, test_user.tenant_id, test_user.id)
    quote = await _quote(client, auth_headers, buyer.id)
    await _accept(client, auth_headers, quote["id"])

    response = await client.patch(
        f"/v1/api/quotes/{quote['id']}/status", json={"status": "draft"}, headers=auth_headers
    )

    assert response.status_code == 409, response.text
    assert "accepted" in response.text
    db_session.expire_all()
    assert db_session.get(Quote, quote["id"]).status == "accepted"


async def test_a_revision_names_what_it_supersedes_and_the_old_one_says_so(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    buyer = _contact(db_session, test_user.tenant_id, test_user.id)
    quote = await _quote(client, auth_headers, buyer.id)
    accepted = await _accept(client, auth_headers, quote["id"])
    agreed_total = accepted["total_amount"]

    revised = await client.post(f"/v1/api/quotes/{quote['id']}/revise", headers=auth_headers)
    assert revised.status_code == 201, revised.text
    new = revised.json()

    assert new["status"] == "draft"
    assert new["supersedes_id"] == quote["id"]
    assert new["total_amount"] == agreed_total, "the revision did not start as a copy"
    assert new["number"] != accepted["number"]

    # The old quote still says what was agreed, and now says what replaced it.
    old = await client.get(f"/v1/api/quotes/{quote['id']}", headers=auth_headers)
    assert old.status_code == 200
    body = old.json()
    assert body["status"] == "accepted"
    assert body["total_amount"] == agreed_total
    assert body["superseded_by_id"] == new["id"]
    assert body["superseded_by_number"] == new["number"]


# ---------------------------------------------------------------------------
# 4. A draft can be discarded; a record cannot
# ---------------------------------------------------------------------------


async def test_a_draft_quote_can_be_discarded(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    buyer = _contact(db_session, test_user.tenant_id, test_user.id)
    quote = await _quote(client, auth_headers, buyer.id)

    response = await client.delete(
        f"/v1/api/quotes/{quote['id']}",
        headers={**auth_headers, "X-Confirm-Password": "SecurePass123!"},
    )

    assert response.status_code == 204, response.text
    db_session.expire_all()
    assert db_session.get(Quote, quote["id"]) is None
    assert db_session.get(Contact, buyer.id) is not None, "the customer went with the quote"


async def test_an_accepted_quote_cannot_be_discarded(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    buyer = _contact(db_session, test_user.tenant_id, test_user.id)
    quote = await _quote(client, auth_headers, buyer.id)
    await _accept(client, auth_headers, quote["id"])

    response = await client.delete(
        f"/v1/api/quotes/{quote['id']}",
        headers={**auth_headers, "X-Confirm-Password": "SecurePass123!"},
    )

    assert response.status_code == 409, response.text
    db_session.expire_all()
    assert db_session.get(Quote, quote["id"]) is not None


async def test_the_discard_needs_the_password(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    buyer = _contact(db_session, test_user.tenant_id, test_user.id)
    quote = await _quote(client, auth_headers, buyer.id)

    response = await client.delete(f"/v1/api/quotes/{quote['id']}", headers=auth_headers)

    assert response.status_code == 403
    db_session.expire_all()
    assert db_session.get(Quote, quote["id"]) is not None


# ---------------------------------------------------------------------------
# 5. One chain, one live revision, and no invoicing from history
# ---------------------------------------------------------------------------


async def test_a_superseded_quote_cannot_be_converted(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """Invoicing the replaced version bills terms the customer no longer agreed to."""
    buyer = _contact(db_session, test_user.tenant_id, test_user.id)
    quote = await _quote(client, auth_headers, buyer.id)
    await _accept(client, auth_headers, quote["id"])
    revised = (await client.post(f"/v1/api/quotes/{quote['id']}/revise", headers=auth_headers)).json()

    response = await client.post(f"/v1/api/quotes/{quote['id']}/convert", headers=auth_headers)

    assert response.status_code == 409, response.text
    assert "was replaced by" in response.text
    assert revised["number"] in response.text

    # And the replacement can still become the invoice, so the refusal points at
    # something that works.
    accepted = await _accept(client, auth_headers, revised["id"])
    assert accepted["status"] == "accepted"


async def test_a_second_revision_of_the_same_quote_is_refused(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """
    Two drafts both claiming to supersede one agreement is two competing versions
    of what the customer agreed to, either of which could be accepted.
    """
    buyer = _contact(db_session, test_user.tenant_id, test_user.id)
    quote = await _quote(client, auth_headers, buyer.id)
    await _accept(client, auth_headers, quote["id"])
    first = (await client.post(f"/v1/api/quotes/{quote['id']}/revise", headers=auth_headers)).json()

    second = await client.post(f"/v1/api/quotes/{quote['id']}/revise", headers=auth_headers)

    assert second.status_code == 409, second.text
    assert first["number"] in second.text
    assert "Revise that one instead" in second.text
