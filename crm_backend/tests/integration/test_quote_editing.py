# tests/integration/test_quote_editing.py
"""
A quote can be corrected, and a corrected quote says so.

A quote could not be edited at all, so a price typed wrong meant a new quote
with a new number and the wrong one stayed in the list forever. The rules this
pins:

- a draft and a sent quote are editable; an accepted, declined, expired or
  converted one is not, because the first is what the customer agreed to and the
  last is already an invoice;
- the totals are recomputed from the lines by the same arithmetic that creates a
  quote, so an edited quote cannot carry a total that disagrees with itself;
- editing a sent quote is recorded, not refused, and the quote then reports that
  it was edited after it was sent - the customer's copy may be out of date, and
  the product says so;
- the revision the caller read comes back with the edit, so two people cannot
  silently overwrite each other;
- marking a sent quote sent again clears the marker, because that is somebody
  saying they have re-sent the corrected copy.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.audit import AuditLog
from app.models.crm import Contact
from app.models.quote import Quote
from app.models.tenant import Tenant

pytestmark = pytest.mark.asyncio

LINES = [
    {
        "description": "Offset printing, 4 colour",
        "quantity": "100",
        "unit_price": "10.00",
        "hsn_sac": "4911",
        "unit": "SHT",
        "tax_rate_bp": 1800,
    }
]


def _contact(db: Session, tenant_id: int, owner_id: int) -> Contact:
    contact = Contact(
        tenant_id=tenant_id,
        name="Editing Buyer",
        phone=f"+1555{uuid.uuid4().int % 10**7:07d}",
        owner_id=owner_id,
        billing_state_code="29",
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


def _gst_workspace(db: Session, tenant_id: int) -> None:
    tenant = db.get(Tenant, tenant_id)
    tenant.legal_name = tenant.legal_name or "Quoting Trading"
    tenant.gstin = "33AABCN1234M1Z5"
    tenant.state_code = "33"
    tenant.address_line1 = "12 Mount Road"
    tenant.currency = "INR"
    db.commit()


async def _quote(client: AsyncClient, headers: dict, contact_id: int) -> dict:
    response = await client.post(
        "/v1/api/quotes", json={"contact_id": contact_id, "items": LINES}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


def _body(quote: dict, **overrides) -> dict:
    body = {
        "contact_id": quote["contact_id"],
        "company_id": quote["company_id"],
        "valid_until": quote["valid_until"],
        "notes": quote["notes"],
        "revision": quote["revision"],
        "items": LINES,
    }
    body.update(overrides)
    return body


async def test_a_draft_can_be_corrected_and_the_total_follows_the_lines(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    _gst_workspace(db_session, test_user.tenant_id)
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    quote = await _quote(client, auth_headers, contact.id)
    assert quote["revision"] == 1

    doubled = [{**LINES[0], "quantity": "200"}]
    edited = await client.put(
        f"/v1/api/quotes/{quote['id']}", json=_body(quote, items=doubled), headers=auth_headers
    )

    assert edited.status_code == 200, edited.text
    body = edited.json()
    assert body["revision"] == 2
    assert body["number"] == quote["number"], "correcting a quote does not renumber it"
    # 200 x 10.00 = 2000 taxable, 18% = 360 tax.
    assert Decimal(body["subtotal"]) == Decimal("2000.00")
    assert Decimal(body["tax_total"]) == Decimal("360.00")
    assert Decimal(body["total_amount"]) == Decimal("2360.00")
    assert len(body["items"]) == 1
    assert Decimal(body["items"][0]["quantity"]) == Decimal("200")


async def test_editing_a_sent_quote_records_it_and_the_quote_admits_it(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """
    The change people actually need is the typo spotted after sending. It is
    recorded, dated and named, and the quote then says the customer's copy may
    be out of date.
    """
    _gst_workspace(db_session, test_user.tenant_id)
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    quote = await _quote(client, auth_headers, contact.id)

    sent = await client.patch(
        f"/v1/api/quotes/{quote['id']}/status", json={"status": "sent"}, headers=auth_headers
    )
    assert sent.status_code == 200, sent.text
    assert sent.json()["last_sent_at"] is not None
    assert sent.json()["edited_since_sent"] is False

    edited = await client.put(
        f"/v1/api/quotes/{quote['id']}",
        json=_body(sent.json(), items=[{**LINES[0], "unit_price": "11.00"}]),
        headers=auth_headers,
    )
    assert edited.status_code == 200, edited.text
    body = edited.json()
    assert body["status"] == "sent", "an edit does not quietly move the quote back to draft"
    assert body["revision"] == 2
    assert body["edited_since_sent"] is True
    assert Decimal(body["total_amount"]) == Decimal("1298.00")

    # The list row carries the same fact, so the marker is not only on the
    # screen somebody happens to open.
    listed = await client.get("/v1/api/quotes", headers=auth_headers)
    row = next(r for r in listed.json() if r["id"] == quote["id"])
    assert row["edited_since_sent"] is True
    assert row["revision"] == 2


async def test_marking_the_corrected_quote_sent_again_clears_the_marker(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """Somebody who has re-sent the corrected copy says so, and the marker goes."""
    _gst_workspace(db_session, test_user.tenant_id)
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    quote = await _quote(client, auth_headers, contact.id)
    await client.patch(
        f"/v1/api/quotes/{quote['id']}/status", json={"status": "sent"}, headers=auth_headers
    )
    edited = await client.put(
        f"/v1/api/quotes/{quote['id']}",
        json=_body(quote, items=[{**LINES[0], "unit_price": "12.00"}]),
        headers=auth_headers,
    )
    assert edited.json()["edited_since_sent"] is True

    again = await client.patch(
        f"/v1/api/quotes/{quote['id']}/status", json={"status": "sent"}, headers=auth_headers
    )
    assert again.status_code == 200, again.text
    assert again.json()["edited_since_sent"] is False


async def test_an_accepted_quote_cannot_be_edited(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """An accepted quote is what the customer agreed to. Changing it rewrites that."""
    _gst_workspace(db_session, test_user.tenant_id)
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    quote = await _quote(client, auth_headers, contact.id)
    accepted = await client.patch(
        f"/v1/api/quotes/{quote['id']}/status", json={"status": "accepted"}, headers=auth_headers
    )
    assert accepted.status_code == 200, accepted.text

    refused = await client.put(
        f"/v1/api/quotes/{quote['id']}",
        json=_body(quote, items=[{**LINES[0], "unit_price": "1.00"}]),
        headers=auth_headers,
    )

    assert refused.status_code == 409, refused.text
    assert "accepted" in refused.text.lower()

    db_session.expire_all()
    row = db_session.get(Quote, quote["id"])
    assert row.revision == 1
    assert Decimal(row.total_amount) == Decimal(str(quote["total_amount"]))


async def test_a_quote_that_moved_on_is_refused_rather_than_overwritten(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """Two people editing the same quote: the second is told, not silently applied."""
    _gst_workspace(db_session, test_user.tenant_id)
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    quote = await _quote(client, auth_headers, contact.id)

    first = await client.put(
        f"/v1/api/quotes/{quote['id']}",
        json=_body(quote, notes="First edit"),
        headers=auth_headers,
    )
    assert first.status_code == 200, first.text

    # The second person still holds revision 1.
    second = await client.put(
        f"/v1/api/quotes/{quote['id']}",
        json=_body(quote, notes="Second edit"),
        headers=auth_headers,
    )

    assert second.status_code == 409, second.text
    assert "changed since you opened it" in second.text

    db_session.expire_all()
    row = db_session.get(Quote, quote["id"])
    assert row.notes == "First edit"


async def test_the_edit_is_written_to_the_audit_trail(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    _gst_workspace(db_session, test_user.tenant_id)
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    quote = await _quote(client, auth_headers, contact.id)

    edited = await client.put(
        f"/v1/api/quotes/{quote['id']}",
        json=_body(quote, items=[{**LINES[0], "quantity": "300"}]),
        headers=auth_headers,
    )
    assert edited.status_code == 200, edited.text

    db_session.expire_all()
    rows = (
        db_session.query(AuditLog)
        .filter(AuditLog.entity == "Quote", AuditLog.entity_id == quote["id"], AuditLog.action == "edit")
        .all()
    )
    assert rows, "editing a quote left no audit row"
    assert rows[0].actor_id == test_user.id
    assert rows[0].changes["revision"] == {"old": 1, "new": 2}
    assert rows[0].changes["total_amount"]["new"] != rows[0].changes["total_amount"]["old"]
